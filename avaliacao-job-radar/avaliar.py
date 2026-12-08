"""Offline ranking pilot. Uses only scoring definitions from a pinned Git snapshot."""

import __future__
import argparse
import ast
import csv
import json
import math
import os
import re
import subprocess
import types
import unicodedata
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
COMMIT = "8851553bddf99fffea70f6c1428bdd863347972e"
CONFIG = set("""
    MIN_FIT_PERCENT SKILL_WEIGHTS SKILL_SYNONYMS _skill_key skill_alias_index canonical_skill canonical_experience
""".split())
MONITOR = set("""
    _normalized_text _has_phrase lexical_posting_text compute_lexical_overlap _AMBIGUOUS_SKILLS
    skill_pattern _scoring_skill_pattern _skill_patterns _SECTION_HEADINGS _HEADING_SECTIONS
    _HEADING_LABELS _SECTION_HEADING _LEGACY_PREFERRED _job_skill_sections _YEARS _YEARS_GAP
    _meets_experience evaluate_job_fit referral_count job_rank_key
""".split())


def definitions(repo: Path, file: str, names: set[str]) -> dict[str, ast.FunctionDef | ast.Assign]:
    # Fixed command, argv only; the checkout path is a single argument.
    source = subprocess.check_output(  # noqa: S603
        ["git", "--no-replace-objects", "-C", str(repo), "cat-file", "blob", f"{COMMIT}:{file}"],  # noqa: S607
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"}, text=True, encoding="utf-8",
    )
    tree = ast.parse(source)
    selected: dict[str, ast.FunctionDef | ast.Assign] = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            name = node.name
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
        else:
            continue
        if name in names:
            selected[name] = node
    if names != selected.keys():
        raise ValueError(f"Snapshot incompleto para {file}: {sorted(names - selected.keys())}")
    return selected


def load_engine(repo):
    # No production import, runtime configuration, HTTP client, or file-side effects.
    env = dict(re=re, unicodedata=unicodedata, math=math, Counter=Counter, lru_cache=lru_cache)
    cfg = types.SimpleNamespace()
    scopes = dict(env, cfg=cfg, get_full_resume_text=lambda: "")
    for file, names, scope in (("config.py", CONFIG, cfg.__dict__), ("job_monitor.py", MONITOR, scopes)):
        scope.update(env)
        nodes = definitions(repo, file, names)
        tree = ast.Module(body=list(nodes.values()), type_ignores=[])
        # Only allowlisted definitions from the pinned commit, never from input CSV or JSON.
        compiled = compile(tree, file, "exec", flags=__future__.annotations.compiler_flag, dont_inherit=True)
        exec(compiled, scope)  # noqa: S102 (pinned, allowlisted definitions)
    node = definitions(repo, "job_monitor.py", {"compute_lexical_overlap"})["compute_lexical_overlap"]
    factors = [n for n in ast.walk(node) if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mult)
               and isinstance(n.right, ast.Constant) and n.right.value == 1.8]
    if len(factors) != 1:
        raise ValueError("Não foi possível isolar o multiplicador 1.8")
    factor = factors[0].right
    if not isinstance(factor, ast.Constant):
        raise ValueError("Multiplicador lexical inesperado")
    factor.value = 1.0
    variant = dict(env)
    tree = ast.Module(body=[node], type_ignores=[])
    exec(compile(tree, "variant_A.py", "exec"), variant)  # noqa: S102 (same pinned code, one constant changed)
    return cfg, scopes, scopes["compute_lexical_overlap"], variant["compute_lexical_overlap"]


def rows(path: Path, fields: str) -> list[dict[str, str]]:
    header = fields.split()
    data: list[dict[str, str]] = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        if next(reader, None) != header:
            raise ValueError(f"Cabeçalho incorreto em {path}; esperado: {fields}")
        for line in reader:
            if not line:
                continue
            if len(line) != len(header):
                raise ValueError(f"CSV malformado: {path}:{reader.line_num}")
            data.append(dict(zip(header, (value.strip() for value in line), strict=True)))
    if not data:
        raise ValueError(f"CSV vazio ou malformado: {path}")
    return data


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


type Profiles = dict[str, dict[str, Any]]
type Jobs = dict[str, dict[str, str]]
type Labels = dict[tuple[str, str], int | None]


def inputs(profiles_path: Path, jobs_path: Path, labels_path: Path) -> tuple[Profiles, Jobs, Labels]:
    profiles = json.loads(profiles_path.read_text(encoding="utf-8"))
    if not isinstance(profiles, dict) or not profiles:
        raise ValueError("Informe perfis fictícios no JSON")
    for name, profile in profiles.items():
        if not name or not isinstance(profile, dict) or not isinstance(profile.get("resume_text"), str):
            raise ValueError(f"Perfil inválido: {name}")
        for field in ("experience", "referrals"):
            counts = profile.get(field, {})
            if not isinstance(counts, dict) or any(
                not k.strip() or type(v) is not int or v < 0 for k, v in counts.items()
            ):
                raise ValueError(f"{name}: {field} deve mapear nomes a inteiros não negativos")
    jobs: Jobs = {}
    companies: dict[str, str] = {}
    descriptions: set[tuple[str, str]] = set()
    for job in rows(jobs_path, "job_id split company_group company source language title description"):
        key, split = job["job_id"], job["split"]
        if (not all(job.values()) or key in jobs or split not in {"ajuste", "cego"}
                or job["language"] not in {"en", "pt", "es"}):
            raise ValueError(f"Vaga duplicada, incompleta ou inválida: {key}")
        company = normalize(job["company_group"])
        if companies.setdefault(company, split) != split:
            raise ValueError(f"Empresa aparece nas duas partições: {company}")
        fingerprint = (normalize(job["title"]), normalize(job["description"]))
        if fingerprint in descriptions:
            raise ValueError(f"Anúncio duplicado: {key}")
        descriptions.add(fingerprint)
        jobs[key] = job
    labels: Labels = {}
    for row in rows(labels_path, "profile_id job_id eligible relevance reason"):
        pair = row["profile_id"], row["job_id"]
        if pair in labels or pair[0] not in profiles or pair[1] not in jobs or not row["reason"]:
            raise ValueError(f"Rótulo duplicado, órfão ou sem justificativa: {pair}")
        eligible, label = row["eligible"], row["relevance"]
        if eligible == "0" and not label:
            labels[pair] = None
        elif eligible == "1" and label in {"0", "1", "2"}:
            labels[pair] = int(label)
        else:
            raise ValueError(f"Use eligible=0 sem nota, ou eligible=1 com nota 0/1/2: {pair}")
    return profiles, jobs, labels


def dcg(grades, k=10):
    return sum((2 ** grade - 1) / math.log2(rank + 2) for rank, grade in enumerate(grades[:k]))


def alert_metrics(grades):
    irrelevant = grades.count(0)
    return dict(volume=len(grades), irrelevant=irrelevant, relevant=grades.count(2),
                irrelevant_rate=irrelevant / len(grades) if grades else None)


def metrics(ranking, threshold, baseline_volume):
    grades = [grade for _, _, grade in ranking]
    ideal = dcg(sorted(grades, reverse=True))
    return dict(
        eligible=len(grades), relevant_available=grades.count(2),
        ndcg10=dcg(grades) / ideal if ideal else None,
        precision5=grades[:5].count(2) / 5,
        precision10=grades[:10].count(2) / 10,
        threshold=alert_metrics([grade for _, score, grade in ranking if score >= threshold]),
        matched_volume=alert_metrics(grades[:baseline_volume]),
    )


def mean(values: list[float | None]) -> float | None:
    numeric = [value for value in values if value is not None]
    return sum(numeric) / len(numeric) if numeric and len(numeric) == len(values) else None


def evaluate(repo: Path, profiles: Profiles, jobs: Jobs, labels: Labels, split: str) -> dict[str, Any]:
    cfg, monitor, original, variant = load_engine(repo)
    pool = sorted(key for key, job in jobs.items() if job["split"] == split)
    if not pool:
        raise ValueError(f"Nenhuma vaga na partição {split}")
    missing = [(p, j) for p in profiles for j in pool if (p, j) not in labels]
    if missing:
        raise ValueError(f"Faltam {len(missing)} rótulos na partição {split}, por exemplo: {missing[:3]}")
    report = {}
    threshold = cfg.MIN_FIT_PERCENT
    for p, profile in profiles.items():
        cfg.USER_EXPERIENCE_YEARS = profile.get("experience", {})
        cfg.NETWORK_CONNECTIONS = profile.get("referrals", {})
        rankings = {}
        for name, lexical in (("baseline", original), ("A_sem_1_8", variant)):
            monitor["compute_lexical_overlap"] = lexical
            ranking = []
            for j in pool:
                label = labels[p, j]
                if label is None:
                    continue
                job = jobs[j]
                score = monitor["evaluate_job_fit"](job["title"], job["description"],
                                                     resume_text=profile["resume_text"])["fit_percent"]
                tie = monitor["job_rank_key"](score, job["company"])[1]
                ranking.append((j, score, label, tie))
            ranking.sort(key=lambda item: (-item[1], -item[3], item[0]))
            rankings[name] = [(j, score, label) for j, score, label, _ in ranking]
        volume = sum(score >= threshold for _, score, _ in rankings["baseline"])
        report[p] = {name: metrics(ranking, threshold, volume) for name, ranking in rankings.items()}
    averages: dict[str, dict[str, Any]] = {}
    for name in ("baseline", "A_sem_1_8"):
        group = [entry[name] for entry in report.values()]
        averages[name] = {key: mean([item[key] for item in group]) for key in ("ndcg10", "precision5", "precision10")}
        for mode in ("threshold", "matched_volume"):
            total = {key: sum(item[mode][key] for item in group) for key in ("volume", "irrelevant", "relevant")}
            rate = total["irrelevant"] / total["volume"] if total["volume"] else None
            averages[name][mode] = {**total, "irrelevant_rate": rate}
    b, a = averages["baseline"], averages["A_sem_1_8"]
    delta = None if a["ndcg10"] is None or b["ndcg10"] is None else a["ndcg10"] - b["ndcg10"]
    rates = [item["threshold"]["irrelevant_rate"] for item in (b, a)]
    sufficient = all(item["baseline"]["eligible"] >= 10 and item["baseline"]["relevant_available"]
                     for item in report.values()) and all(rate is not None for rate in rates)
    gates = None if not sufficient else dict(
        ndcg10=delta is not None and delta >= 0.03 - 1e-12,
        precision5=a["precision5"] >= b["precision5"],
        irrelevant_rate=rates[1] <= rates[0],
        relevant_at_matched_volume=a["matched_volume"]["relevant"] >= b["matched_volume"]["relevant"],
    )
    return dict(commit=COMMIT, split=split, threshold=threshold, postings=len(pool), per_profile=report,
                overall=averages, ndcg10_delta=delta, gates=gates)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=HERE.parent)
    parser.add_argument("--profiles", type=Path, default=HERE / "perfis.json")
    parser.add_argument("--jobs", type=Path, required=True)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--split", choices=("ajuste", "cego"), required=True)
    args = parser.parse_args()
    try:
        profiles, jobs, labels = inputs(args.profiles, args.jobs, args.labels)
        report = evaluate(args.repo, profiles, jobs, labels, args.split)
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
