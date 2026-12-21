# ADR-014: Interactive Two-Stage Gemini Interview Simulator with BARS Assessment

- **Status:** Accepted (`APPROVED 2026-12-21`)
- **Amends:** Extends [ADR-012](ADR-012-interview-coach.md) (retaining 5-question quick prep while adding a scientifically grounded interactive two-stage simulator and expanding the shared technical skill vocabulary).

## Context

`ADR-012` introduced a single-shot 5-question generator (`coachPrompt` / `coachQuestions`) with a 37-skill English list and no interactive dialogue or candidate evaluation. An audit against the AI Engineering Architecture Playbook v3.5.0 and personnel-selection research found three gaps:

1. **Arbitrary 5-question cap:** Five static questions without follow-up probing does not reflect the tech industry standard for either Tech Recruiter screens or Technical Interviews.
2. **Scientific evidence on structured interviewing:**
   - **Sackett, Zhang, Berry & Lievens (2022, *Journal of Applied Psychology*)** revised Schmidt & Hunter (1998) and established operational validity **`r = 0.42`** for structured interviews vs. **`r = 0.19`** for unstructured interviews (~2.2× higher predictive validity).
   - **Levashina, Hartwell, Morgeson & Campion (2014, *Personnel Psychology*, 67:241–293)** established that validity depends on standardized job-related questions combined with **structured probing (follow-ups)** and **Behaviorally Anchored Rating Scales (BARS)**.
   - **Industry practice (Google re:Work Structured Interviewing, Amazon Bar Raiser):** separates a **Tech Recruiter Screen** (scope, motivation, collaboration, logistics + clarifying follow-ups) from a **Technical Interview** (2–3 deep practical/troubleshooting/design scenarios with iterative follow-up probing + STAR behavioral evidence), scored on a **4-point BARS rubric** (`1 = Weak`, `2 = Mixed`, `3 = Strong`, `4 = Exceptional`) with literal evidence rather than an uncalibrated pass/fail percentage.
3. **Narrow skill vocabulary:** The 37-word allowlist omitted common support, SRE, observability, IAM/security, database, and CI/CD skills (`splunk`, `datadog`, `siem`, `iam`, `jira`, `sre`, `postgresql`, `oracle`, `redis`, `kafka`, etc.).

## Decision Criteria (Ranked)

1. **Privacy & Security (Zero PII leak, BYOK isolation, prompt-injection containment):** Keep everything 100% client-side/local; wrap every candidate turn in `<untrusted_data>`; keep BYOK Gemini key strictly in tab-scoped `sessionStorage` with explicit Clear; never persist transcripts or mix output into résumé exports.
2. **Assessment Integrity & Honesty (Playbook §3.5.2):** Use a 4-point BARS rubric across 5 competencies with cited evidence and an explicit non-official disclaimer before start and on the final scorecard. Never fabricate an employer-calibrated hire probability.
3. **Offline ↔ Online Parity (`AGENTS.md`):** Deliver identical state-machine rules, BARS schema, skill vocabulary, and locales (`en-US`, `pt-BR`, `es-MX`) in both the browser (`docs/interview-simulator.mjs` + `docs/ats-optimizer.html`) and local CLI (`interview_simulator.py` + `resume_optimizer.py --simulate`).
4. **Bounded Cost & Resilience (`S-LLM`, §3.6.2):** Code-enforced turn caps (max 16 turns + 1 scorecard call), 2,000-char reply cap, full Gemini 4xx/5xx error catalog (incl. `402`/`429`), and graceful recovery without losing in-memory transcript.

## Options Considered

- **Option A (Chosen):** Add an interactive two-stage simulator (`Tech Recruiter` → `Technical Interviewer` → `BARS Scorecard`) alongside the existing H-003 Quick Prep in `ats-optimizer.html` and CLI `--simulate`, sharing a deterministic state machine, expanded ~105-skill vocabulary, BYOK `sessionStorage` key handling, and localized unofficial disclaimers.
- **Option B:** Browser-only simulator replacing H-003. Rejected: breaks Offline ↔ Online parity and removes 1-click quick prep.
- **Option C:** Keep static one-shot generation and raise 5 questions to 12. Rejected: lacks structured probing (Levashina et al. 2014) and interactive candidate assessment.

## Decision

Implement **Option A**:

1. **Deterministic Two-Stage State Machine (`docs/interview-simulator.mjs` & `interview_simulator.py`):**
   - **Stage 1 (`recruiter`):** 3–6 turns covering role motivation, scope alignment, collaboration, and practical expectations with adaptive follow-up probes.
   - **Stage 2 (`technical`):** 6–10 turns covering 2 deep practical/debugging/design scenarios + 1 STAR behavioral scenario with iterative follow-up probing.
   - **Stage 3 (`scorecard`):** Single structured BARS evaluation across 5 competencies (`communication`, `technical_depth`, `problem_decomposition`, `star_evidence`, `gap_readiness`), scored `1–4` with quoted evidence, coaching tips, strengths, and improvement roadmap. Overall score (`1.0–4.0`) and band (`weak` / `mixed` / `strong` / `exceptional`) are computed deterministically in code.
   - Hard cap of **16 conversational turns** + **1 scorecard call**, max **2,000 characters** per user reply, and user-initiated **"Finish & Evaluate Now"** after ≥1 reply (including partial recovery after a 4xx/5xx API error).
2. **BYOK Token & Mandatory Unofficial Disclaimer:**
   - Reuses tab-scoped `sessionStorage` (`session-keys.mjs`) with visible **Clear Gemini key** button in the browser, and `GEMINI_API_KEY` env var in CLI.
   - Requires explicit fresh acknowledgement of an unofficial-simulation disclaimer before turn 1 (and displays it persistently on the final BARS scorecard) in `en-US`, `pt-BR`, and `es-MX`.
3. **Ripple-Effect (`S-STATE`, `S-LLM`):**
   - Chat transcript stays strictly in volatile tab memory and is wiped on `pagehide`, job/input change, or reset; never written to `localStorage`, Git, or `#draft` / `#ats-sheet` résumé exports.
   - All model output is schema-validated, checked against HTML/URL/key-reflection patterns, and rendered strictly via DOM text nodes (`textContent`) under existing strict CSP (`connect-src` unchanged).

## Premises & Revisit-If

- **Premise:** Users supply their own Gemini API key directly from browser/CLI with zero project backend.
- **Revisit-If:** A future version introduces user-opt-in local audio/speech I/O or server-side session persistence (would require a new privacy ADR and threat model).
