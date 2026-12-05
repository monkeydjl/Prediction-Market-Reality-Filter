#!/usr/bin/env bash
# Push, wait for the CI run this push triggers, and report one verdict.
#
# Usage:
#   backend/scripts/ci_push.sh [--dry-run] [--sample] [--gates]
#
#   --dry-run   show what would be pushed and which commit to watch; change nothing
#   --sample    after the run, print the backend-tests triple in the shape §4.2 wants
#   --gates     run the five local gates first and abort if any fails
#   --gates-only  run the gates and exit (no push) -- use before committing
#
# Deliberately knows nothing about NOISE_RATIO, the window endpoints, or the
# ledger. Those are moving numbers (docs/ops/CI_TIMING.md §4.2): a script that
# keeps a copy of them goes stale silently, and the whole point of the timing
# contract is that a stale copy is indistinguishable from a correct one.
set -uo pipefail

REPO_SLUG="monkeydjl/Prediction-Market-Reality-Filter"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PY="$ROOT/.venv/Scripts/python.exe"
[ -x "$PY" ] || PY="python"

DRY=0; SAMPLE=0; GATES=0; GATES_ONLY=0
for arg in "$@"; do
  case "$arg" in
    --dry-run)    DRY=1 ;;
    --sample)     SAMPLE=1 ;;
    --gates)      GATES=1 ;;
    --gates-only) GATES_ONLY=1 ;;
    -h|--help) awk 'NR>1 && /^#/ {print; next} NR>1 {exit}' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) printf 'unknown argument: %s\n' "$arg" >&2; exit 2 ;;
  esac
done

# The five gates, in one place, so --gates and --gates-only cannot drift apart.
run_gates() {
  echo "== local gates =="
  "$PY" -m ruff check . || { echo "GATE FAILED: ruff" >&2; return 1; }
  "$PY" backend/scripts/lint_scan_guard.py || { echo "GATE FAILED: lint_scan_guard" >&2; return 1; }
  ( cd backend && "$PY" -m mypy app/ ) || { echo "GATE FAILED: mypy" >&2; return 1; }
  ( cd backend && PYTHONPATH=. "$PY" scripts/generate_types.py --check ) \
    || { echo "GATE FAILED: generate_types --check" >&2; return 1; }
  ( cd backend && "$PY" -m pytest tests/test_ci_timing.py -q -p no:cacheprovider \
      --junitxml="$ROOT/.workbuddy/tmp/junit_ci_push.xml" >/dev/null ) \
    || { echo "GATE FAILED: pytest" >&2; return 1; }
  "$PY" backend/scripts/verdict.py junit "$ROOT/.workbuddy/tmp/junit_ci_push.xml" \
    || { echo "GATE FAILED: junit verdict (see above)" >&2; return 1; }
  echo "gates green"
}

if [ "$GATES_ONLY" -eq 1 ]; then
  cd "$ROOT" || exit 1
  run_gates || exit 1
  exit 0
fi

cd "$ROOT" || exit 1

# ---------------------------------------------------------------- preconditions
REMOTE_REF="$(git rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null)"
if [ -z "$REMOTE_REF" ]; then
  echo "no upstream configured for this branch; nothing to compare against" >&2
  exit 1
fi

HEAD_SHA="$(git rev-parse HEAD)"
HEAD_SHORT="$(git rev-parse --short=7 HEAD)"

mapfile -t PENDING < <(git log "$REMOTE_REF..HEAD" --oneline)
if [ "${#PENDING[@]}" -eq 0 ]; then
  echo "nothing to push: $REMOTE_REF already at $HEAD_SHORT"
  exit 0
fi

echo "upstream: $REMOTE_REF"
echo "to push ${#PENDING[@]} commit(s):"
printf '  %s\n' "${PENDING[@]}"

if [ -n "$(git status --porcelain)" ]; then
  echo
  echo "WARNING: working tree is not clean -- CI will test the committed tree, not this."
  echo "  (uncommitted files are not part of the push; that is normal, just say it out loud)"
fi

if [ "$DRY" -eq 1 ]; then
  echo
  echo "dry run: would push and then watch the run whose head_sha is $HEAD_SHORT"
  exit 0
fi

# ---------------------------------------------------------------------- gates
if [ "$GATES" -eq 1 ]; then
  echo
  run_gates || exit 1
fi

# ----------------------------------------------------------------------- push
echo
echo "== push =="
PUSH_OUT="$(git push 2>&1)"; PUSH_RC=$?
printf '%s\n' "$PUSH_OUT"

if [ "$PUSH_RC" -ne 0 ]; then
  case "$PUSH_OUT" in
    *401*|*"Authentication failed"*)
      echo >&2 "AUTH failure, not network: run 'gh auth setup-git' and retry."
      exit 1 ;;
    *schannel*|*"SSL/TLS"*|*handshake*)
      echo "transient TLS failure -- retrying once in 3 s (do not touch auth)" >&2
      sleep 3
      git push || { echo >&2 "push failed twice; stop and read the error above"; exit 1; } ;;
    *)
      echo >&2 "push failed (rc=$PUSH_RC); not retrying -- read the error above"
      exit 1 ;;
  esac
fi

# ------------------------------------------------------------- find the run
echo
echo "== waiting for the run on $HEAD_SHORT =="
RUN_ID=""
for attempt in $(seq 1 20); do
  # The API can lag or blip with EOF; both are retried, neither is a failure.
  RUN_ID="$(gh api "repos/$REPO_SLUG/actions/runs?per_page=8&branch=main" \
              --jq ".workflow_runs[] | select(.head_sha==\"$HEAD_SHA\") | .id" 2>/dev/null \
            | head -1)"
  [ -n "$RUN_ID" ] && break
  sleep 5
done
if [ -z "$RUN_ID" ]; then
  echo >&2 "no run appeared for $HEAD_SHORT after ~100 s; open the Actions tab"
  exit 1
fi
echo "run $RUN_ID  ->  https://github.com/$REPO_SLUG/actions/runs/$RUN_ID"

# ------------------------------------------------------------------- watch it
LOG="$ROOT/.workbuddy/tmp/ci_push_${HEAD_SHORT}.log"
gh run watch "$RUN_ID" --exit-status > "$LOG" 2>&1
WATCH_RC=$?
printf 'WATCH_EXIT=%s\n' "$WATCH_RC" >> "$LOG"

echo
echo "== result =="
grep -E '^[✓X]' "$LOG" | sort -u
printf 'WATCH_EXIT=%s\n' "$WATCH_RC"
sed -n '/ANNOTATIONS/,$p' "$LOG" | grep '^!' | sed 's/^/  /'

# ------------------------------------------------------------------- sampling
if [ "$SAMPLE" -eq 1 ]; then
  echo
  echo "== backend-tests sample (reference: docs/ops/CI_TIMING.md section 4.2) =="
  JOB_ID="$(gh api "repos/$REPO_SLUG/actions/runs/$RUN_ID/jobs" \
              --jq '.jobs[] | select(.name=="backend-tests") | .id' 2>/dev/null)"
  if [ -z "$JOB_ID" ]; then
    echo "no backend-tests job in this run" >&2
  else
    SUMMARY="$(gh api "repos/$REPO_SLUG/actions/jobs/$JOB_ID/logs" 2>/dev/null \
                 | grep -oE '[0-9]+ passed, [0-9]+ skipped.* in [0-9.]+s' | tail -1)"
    WITNESS="$(gh api "repos/$REPO_SLUG/actions/jobs/$JOB_ID" \
                 --jq '[.steps[] | select(.name=="Type-check backend (mypy)")] | first
                       | ((.completed_at|fromdate) - (.started_at|fromdate))' 2>/dev/null)"
    if [ -z "$SUMMARY" ]; then
      echo "could not read the pytest summary line; sample by hand" >&2
    else
      printf '%s\n' "$SUMMARY"
      echo "witness_s (mypy step box): ${WITNESS:-?}"
      echo "$SUMMARY" | "$PY" -c '
import re, sys
line = sys.stdin.read()
passed, skipped, secs = re.search(r"(\d+) passed, (\d+) skipped.* in ([\d.]+)s", line).groups()
elements = int(passed) + int(skipped)
witness = sys.argv[1]
if witness.strip().lstrip("-").isdigit() and int(witness) > 0:
    norm = float(secs) / elements * 1000.0 / int(witness)
    print("elements\t%d" % elements)
    print("normalised\t%.4f" % norm)
    print("ledger row\t%s\t%s\t%s\t%d\t%s"
          % (sys.argv[2], sys.argv[3], secs, elements, witness))
else:
    print("elements\t%d" % elements)
    print("normalised\t? (witness unreadable)")
' "$WITNESS" "$RUN_ID" "$HEAD_SHORT"
      echo
      echo "the comparison set and the two trigger lines are in §4.2; this script"
      echo "prints the row, it does not decide, and it does not append to any ledger."
    fi
  fi
fi
