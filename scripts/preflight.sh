#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

missing=0
for tool in git node python3.12 ruff mypy bandit pip-audit zizmor gitleaks; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    printf 'Missing required command: %s\n' "$tool" >&2
    missing=1
  fi
done
if (( missing != 0 )); then
  printf 'Activate the project environment and provide the missing tools before running preflight.\n' >&2
  exit 127
fi

run() {
  printf '\n==> %s\n' "$1"
  shift
  "$@"
}

run 'Ruff lint' ruff check .
run 'Mypy static type check' mypy .
run 'Bandit SAST' bandit -c pyproject.toml -r .
run 'Installed dependency consistency' python3.12 -m pip check
run 'Locked dependency audit' pip-audit --disable-pip --no-deps --require-hashes -r requirements.lock
run 'Workflow security lint' zizmor --offline .github/workflows
run 'Git history secret scan' gitleaks git --redact .
run 'Staged changes secret scan' gitleaks git --redact --staged .
case "$(uname -s)" in
  Darwin) offline=(sandbox-exec -p '(version 1) (allow default) (deny network*)') ;;
  Linux) offline=(unshare --user --map-root-user --net --) ;;
  *) printf 'No supported network isolation for this platform.\n' >&2; exit 1 ;;
esac
if ! "${offline[@]}" python3.12 -B -c 'pass'; then
  printf 'Cannot establish network isolation for unit tests.\n' >&2
  exit 1
fi

run 'Core unit tests and Python/Node contract fixtures (offline)' "${offline[@]}" python3.12 -B -m unittest discover -s tests -v
run 'Matching evaluation unit tests (offline)' "${offline[@]}" python3.12 -B -m unittest discover -s matching_evaluation -v

printf '\nAll preflight checks passed.\n'
