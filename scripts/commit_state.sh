#!/usr/bin/env bash
# Usage: scripts/commit_state.sh "<commit message>" <file> [<file> ...]
# Run from a GitHub Actions checkout on the default branch. Writer jobs must
# share one concurrency group; retries cover concurrent upstream changes.
set +x +v
set -euo pipefail

fail() { printf '%s\n' "::error::$1" >&2; exit 1; }
[[ $# -ge 2 && -n $1 ]] || fail 'Expected a commit message and state paths.'
message=$1
shift

paths=()
private_export=false
for path in "$@"; do
  case "$path" in
    data/latest_matches.json|data/latest_audit.json|state/glassdoor_registry.json|state/batch_staging.json|state/audit_staging.json) private_export=true ;;
    seen_jobs.json|user_profile.json|weekly_audit_report.md|state/ats_registry.json|state/discovered_career_pages.json|state/pending_roles.json|state/chatops_limits.json|state/company_catalog.json|state/board_health_report.json) ;;
    *) fail 'State path is not on the allowlist.' ;;
  esac
  # Bash 3 (used by some local test environments) treats empty arrays specially.
  for previous in ${paths[@]+"${paths[@]}"}; do
    [[ $path != "$previous" ]] || fail 'Duplicate state path.'
  done
  paths+=("$path")
done

[[ ${GITHUB_ACTIONS:-} == true && -n ${GH_TOKEN:-} && -n ${GITHUB_EVENT_PATH:-} ]] ||
  fail 'GitHub Actions event context and GH_TOKEN are required.'
[[ ${GITHUB_REPOSITORY:-} =~ ^[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+$ &&
   $GITHUB_REPOSITORY != */. && $GITHUB_REPOSITORY != */.. ]] || fail 'Invalid repository name.'
unset token
token=$GH_TOKEN
unset GH_TOKEN GITHUB_TOKEN
# Do not inherit trace settings, repository overrides, or injected Git options.
for variable in ${!GIT_@}; do unset "$variable"; done
export LC_ALL=C GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 GIT_NO_REPLACE_OBJECTS=1

branch=$(python - "$GITHUB_EVENT_PATH" "$GITHUB_REPOSITORY" "$private_export" <<'PY'
import json
import sys

try:
    with open(sys.argv[1], encoding="utf-8") as source:
        repo = json.load(source)["repository"]
    branch = repo["default_branch"]
    if sys.argv[3] == "true" and repo.get("private") is not True:
        sys.exit(1)
    if repo["full_name"].casefold() != sys.argv[2].casefold() or not isinstance(branch, str):
        sys.exit(1)
    if not branch or any(ord(char) < 33 or ord(char) > 126 for char in branch):
        sys.exit(1)
    print(branch)
except (OSError, ValueError, KeyError, TypeError, AttributeError):
    sys.exit(1)
PY
) || fail 'Could not verify the repository default branch.'
branch_ref="refs/heads/$branch"
[[ ${GITHUB_REF:-} == "$branch_ref" && ${GITHUB_REF_NAME:-} == "$branch" ]] ||
  fail 'State persistence requires a default-branch run.'
verify_private_export() {
  [[ $private_export == false ]] || GITHUB_TOKEN="$token" python -c \
    'from core_setup import enforce_private_actions_guard; enforce_private_actions_guard()' ||
    fail 'Could not verify a private repository for dashboard state.'
}
verify_private_export
git check-ref-format "$branch_ref" >/dev/null 2>&1 || fail 'Invalid default branch ref.'
remote="https://github.com/$GITHUB_REPOSITORY.git"
[[ $(git ls-remote --get-url "$remote" 2>/dev/null) == "$remote" ]] || fail 'Unexpected remote URL.'
# The fetch URL check does not see pushInsteadOf rules. Refuse them entirely.
if git config --get-regexp '^url\..*\.pushinsteadof$' >/dev/null 2>&1; then
  fail 'Unexpected push URL rewrite configuration.'
else
  [[ $? == 1 ]] || fail 'Could not verify push URL configuration.'
fi
prefix=$(git rev-parse --show-prefix)
[[ -z $prefix ]] || fail 'Run state persistence from the checkout root.'
checkout=$(git rev-parse --verify HEAD)
merge_script="$(dirname -- "$0")/merge_seen_jobs.py"

scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
trap 'exit 1' HUP INT TERM
export GIT_INDEX_FILE="$scratch/index"

# Read exact tree entries without accepting symlinks, submodules, or executable state.
# $1 is a resolved commit ID, $2 is a literal allowlisted path.
state_oid() {
  local entry parent
  if [[ $2 == state/* || $2 == data/* ]]; then
    parent=$(git ls-tree "$1" -- "${2%%/*}") || return 1
    [[ -z $parent || $parent == '040000 tree '* ]] || return 1
  fi
  entry=$(git ls-tree "$1" -- "$2") || return 1
  [[ -n $entry ]] || return 0
  [[ $entry =~ ^100644\ blob\ ([a-f0-9]{40}|[a-f0-9]{64})$'\t' &&
     ${entry#*$'\t'} == "$2" ]] || return 1
  printf '%s\n' "${BASH_REMATCH[1]}"
}

validate() {
  case "$1" in
    seen_jobs.json) python "$merge_script" --validate-seen "$2" ;;
    data/latest_matches.json) python -m matches_export matches "$2" ;;
    data/latest_audit.json) python -m matches_export audit "$2" ;;
    *.json) python "$merge_script" --validate-json "$2" ;;
  esac
}

changed=()
mkdir -p "$scratch/local/state" "$scratch/local/data"
for path in "${paths[@]}"; do
  if [[ $path == state/* || $path == data/* ]]; then
    parent=${path%%/*}
    [[ ! -L $parent && ( ! -e $parent || -d $parent ) ]] || fail 'Unsafe state directory.'
  fi
  [[ ! -L $path ]] || fail 'State paths must not be symlinks.'
  [[ -e $path ]] || continue  # An absent output is never a request to delete state.
  [[ -f $path && ! -x $path ]] || fail 'State paths must be regular, non-executable files.'
  cp -- "$path" "$scratch/local/$path"
  validate "$path" "$scratch/local/$path"
  before=$(state_oid "$checkout" "$path") || fail 'Unsafe state entry in checked-out commit.'
  local_oid=$(git hash-object --no-filters -- "$scratch/local/$path")
  [[ $local_oid == "$before" ]] || changed+=("$path")
done
[[ -n ${changed[0]:-} ]] || exit 0

# Give Git credentials only in its HTTPS transport. Never display transport output,
# persist credentials, follow redirects, or put secrets in arguments or URLs.
auth_header="Authorization: Basic $(printf 'x-access-token:%s' "$token" | base64 | tr -d '\r\n')"
network_git() {
  RADAR_STATE_AUTH="$auth_header" GIT_ASKPASS=/bin/false git \
    -c credential.helper= -c http.extraHeader= -c http.followRedirects=false -c http.sslVerify=true \
    --config-env="http.$remote.extraHeader=RADAR_STATE_AUTH" "$@" >/dev/null 2>&1
}

for attempt in 1 2 3; do
  network_git fetch --quiet --no-tags --no-recurse-submodules --no-auto-maintenance "$remote" "$branch_ref" ||
    fail 'Could not fetch the default branch.'
  tip=$(git rev-parse --verify 'FETCH_HEAD^{commit}')
  git read-tree "$tip"
  for path in "${changed[@]}"; do
    before=$(state_oid "$checkout" "$path") || fail 'Unsafe state entry in checked-out commit.'
    upstream=$(state_oid "$tip" "$path") || fail 'Unsafe state entry on the default branch.'
    candidate="$scratch/local/$path"
    if [[ -n $upstream ]]; then
      git cat-file blob "$upstream" > "$scratch/upstream"
      if [[ $path == seen_jobs.json ]]; then
        python "$merge_script" "$candidate" "$scratch/upstream"
        candidate="$scratch/upstream"
      else
        validate "$path" "$scratch/upstream"
      fi
    fi
    oid=$(git hash-object --no-filters -- "$candidate")
    [[ $oid != "$upstream" ]] || continue
    if [[ $path != seen_jobs.json && $before != "$upstream" ]]; then
      fail 'State changed upstream since checkout; rerun on the default branch.'
    fi
    git hash-object -w --no-filters -- "$candidate" >/dev/null
    git update-index --add --cacheinfo "100644,$oid,$path"
  done
  tree=$(git write-tree)
  [[ $tree != "$(git rev-parse --verify "$tip^{tree}")" ]] || exit 0
  commit=$(git -c user.name='github-actions[bot]' \
    -c user.email='41898282+github-actions[bot]@users.noreply.github.com' \
    commit-tree --no-gpg-sign "$tree" -p "$tip" -m "$message [skip ci]")
  verify_private_export
  if network_git -c push.followTags=false push --quiet --no-verify --no-signed --recurse-submodules=no \
    "$remote" "$commit:$branch_ref"; then
    exit 0
  fi
  if [[ $attempt -lt 3 ]]; then
    printf 'State push failed (attempt %s); retrying.\n' "$attempt" >&2
    sleep "$((attempt * 10))"
  fi
done
fail 'Could not persist state after three push attempts.'
