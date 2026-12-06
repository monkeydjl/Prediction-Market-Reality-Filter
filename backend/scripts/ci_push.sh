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
#
# One thing it does know: ``gh run watch`` can drop on a transient API blip and
# exit 1 while the run is still going. The watcher's exit code is therefore
# never the verdict -- the run's own state is re-read after every attempt, and
# the script's exit status follows the run (0 green, 1 red, 2 unreadable).
set -uo pipefail

REPO_SLUG="monkeydjl/Prediction-Market-Reality-Filter"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PY="$ROOT/.venv/Scripts/python.exe"
[ -x "$PY" ] || PY="python"

DRY=0; SAMPLE=0; GATES=0; GATES_ONLY=0; REHEARSE=""; WATCH_MODE="gh"; WATCH_SLEEP=20
for arg in "$@"; do
  case "$arg" in
    --dry-run)    DRY=1 ;;
    --sample)     SAMPLE=1 ;;
    --gates)      GATES=1 ;;
    --gates-only) GATES_ONLY=1 ;;
    # hidden test hook; see the comment at the branch below -- not in --help
    --_rehearse=*) REHEARSE="${arg#--_rehearse=}"; WATCH_MODE="api"; WATCH_SLEEP=1 ;;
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

# ------------------------------------------------------- watch one run, report
# ``gh run watch`` gives up on a transient API blip while the run is still
# going, and its exit code then says "failed" about a run that is fine. So that
# exit code is only a hint: after every attempt ask the run itself, and only a
# *completed* run ends the loop. A red run is reported red; a dropped watch is
# not a verdict at all. Extracted into a function so the rehearse hook below can
# drive this exact path without pushing.
watch_and_report() {
  local attempt state_read ANNOT ANNOT_TOTAL ANNOT_UNIQ
  LOG="$ROOT/.workbuddy/tmp/ci_push_${HEAD_SHORT}.log"
  : > "$LOG"
  WATCH_RC=0
  RUN_STATE="unreadable"
  for attempt in $(seq 1 20); do
    if [ "$WATCH_MODE" = "api" ]; then
      # rehearse mode: a deliberately broken request, i.e. the failure an API
      # blip produces -- but the state read below is the real one.
      gh api "repos/$REPO_SLUG/actions/runs/$RUN_ID/__rehearse__" >> "$LOG" 2>&1
    else
      gh run watch "$RUN_ID" --exit-status >> "$LOG" 2>&1
    fi
    WATCH_RC=$?
    # gh api prints error bodies (the 404 JSON) on *stdout*, so a failed read has
    # to be rejected twice: by its exit code, and by the shape of what came back.
    # Without this, "Not Found" would flow into RUN_STATE and be printed as one.
    state_read="$(gh api "repos/$REPO_SLUG/actions/runs/$RUN_ID" \
                    --jq '.status + " " + (.conclusion // "-")' 2>/dev/null)"
    if [ $? -ne 0 ] || [ -z "$state_read" ]; then
      RUN_STATE="unreadable"
    else
      case "$state_read" in
        completed\ *|in_progress*|queued*|waiting*|requested*|pending*)
          RUN_STATE="$state_read" ;;
        *) RUN_STATE="unreadable" ;;
      esac
    fi
    case "$RUN_STATE" in
      completed\ *) break ;;
    esac
    printf '  watch dropped (rc=%s, run: %s); re-attaching\n' "$WATCH_RC" "$RUN_STATE" >&2
    sleep "$WATCH_SLEEP"
  done
  # One line, written once: the ledger file's shape stays what readers expect,
  # even though the loop above may have run several watches.
  printf 'WATCH_EXIT=%s\n' "$WATCH_RC" >> "$LOG"

  case "$RUN_STATE" in
    completed\ success) RUN_OK=0 ;;
    completed\ *)       RUN_OK=1 ;;
    *)                  RUN_OK=2 ;;
  esac

  echo
  echo "== result =="
  grep -E '^[✓X]' "$LOG" | sort -u
  printf 'WATCH_EXIT=%s\n' "$WATCH_RC"
  printf 'RUN_STATE=%s\n' "$RUN_STATE"
  case "$RUN_OK" in
    0) : ;;
    1) printf 'the run finished with %s\n' "${RUN_STATE#completed }" >&2 ;;
    *) echo 'could not read the final run state; open the Actions tab' >&2 ;;
  esac
  # Annotations repeat: ``gh run watch`` reprints the same notice on every poll,
  # so one run produced 173 lines carrying four distinct ones. Dedupe, and say
  # how much was folded away -- that count is the evidence they were repeats.
  # (The ✓ lines above already do this; this block used not to, and the two
  # shapes disagreeing inside one section is how it went unnoticed.)
  ANNOT="$(sed -n '/ANNOTATIONS/,$p' "$LOG" | grep '^!' || true)"
  if [ -n "$ANNOT" ]; then
    ANNOT_TOTAL="$(printf '%s\n' "$ANNOT" | wc -l | tr -d ' ')"
    ANNOT_UNIQ="$(printf '%s\n' "$ANNOT" | sort -u | wc -l | tr -d ' ')"
    printf '%s\n' "$ANNOT" | sort -u | sed 's/^/  /'
    [ "$ANNOT_TOTAL" -ne "$ANNOT_UNIQ" ] \
      && printf '  (%s annotation lines -> %s unique)\n' "$ANNOT_TOTAL" "$ANNOT_UNIQ"
  fi
  return 0
}

# Hidden fault-injection hook. It is deliberately absent from --help, which only
# prints the leading comment block; the comment lives down here for that reason.
# It rehearses the watch loop against a run that already exists, without pushing
# and without touching a commit: every "watch" call becomes a broken ``gh api``
# request, while the state read stays real. That is the one property worth
# testing -- the verdict must come from the run, never from the watcher.
#   backend/scripts/ci_push.sh --_rehearse=<run_id>
# Sampling is skipped here on purpose: this hook tests the loop, not the triple.
if [ -n "$REHEARSE" ]; then
  RUN_ID="$REHEARSE"
  HEAD_SHORT="rehearse"
  echo "== rehearse: 'gh run watch' is replaced by a broken gh api call =="
  watch_and_report
  exit "$RUN_OK"
fi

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
watch_and_report

# ------------------------------------------------------- read one job's log
# The log is a second network call, and it fails on its own schedule. On run
# 47668071480 one EOF here threw away an otherwise complete sample: the job-id
# listing above had already succeeded, and only that loop had retries. A
# finished job's log is immutable, so retrying cannot read a half-written file.
# Kept as a function so a drill can source exactly this text and drive it with a
# stub ``gh`` -- no push, no run, no hand-copied body.
read_job_log() {              # $1 = job id -> LOG_TEXT, returns 1 if unreadable
  local attempt
  LOG_TEXT=""
  for attempt in $(seq 1 5); do
    LOG_TEXT="$(gh api "repos/$REPO_SLUG/actions/jobs/$1/logs" 2>/dev/null)"
    [ -n "$LOG_TEXT" ] && break
    sleep 5
  done
  [ -n "$LOG_TEXT" ]
}

# ------------------------------------------------------------------- sampling
if [ "$SAMPLE" -eq 1 ]; then
  echo
  echo "== backend-tests sample (reference: docs/ops/CI_TIMING.md section 4.2) =="
  JOB_ID=""
  for attempt in $(seq 1 5); do
    JOB_ID="$(gh api "repos/$REPO_SLUG/actions/runs/$RUN_ID/jobs" \
                --jq '.jobs[] | select(.name=="backend-tests") | .id' 2>/dev/null)"
    [ -n "$JOB_ID" ] && break
    sleep 5
  done
  if [ -z "$JOB_ID" ]; then
    # "not listed yet" and "not in this workflow" are different problems; the
    # run's own state is what tells them apart.
    case "$RUN_STATE" in
      completed\ *) echo "no backend-tests job in this completed run -- check the workflow file" >&2 ;;
      *)            printf 'backend-tests job not listed yet (run: %s); sample by hand later\n' "$RUN_STATE" >&2 ;;
    esac
  elif ! read_job_log "$JOB_ID"; then
    # Until 2026-12-06 the next branch's message covered two different failures:
    # a dropped connection (nothing read) and a log that read fine but no longer
    # matches the pattern. They need different actions, so they have different
    # messages now -- and both print the job id, because fetching it by hand is
    # the one thing still possible.
    printf 'job log unreadable after 5 tries (job %s, run %s); fetch by hand:\n' \
      "$JOB_ID" "$RUN_ID" >&2
    printf '  gh api repos/%s/actions/jobs/%s/logs\n' "$REPO_SLUG" "$JOB_ID" >&2
  else
    SUMMARY="$(printf '%s\n' "$LOG_TEXT" \
                 | grep -oE '[0-9]+ passed, [0-9]+ skipped.* in [0-9.]+s' | tail -1)"
    WITNESS="$(gh api "repos/$REPO_SLUG/actions/jobs/$JOB_ID" \
                 --jq '[.steps[] | select(.name=="Type-check backend (mypy)")] | first
                       | ((.completed_at|fromdate) - (.started_at|fromdate))' 2>/dev/null)"
    if [ -z "$SUMMARY" ]; then
      printf 'job %s log read (%s chars) but no pytest summary line; sample by hand\n' \
        "$JOB_ID" "${#LOG_TEXT}" >&2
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

# Exit status follows the run, not the watcher: 0 green, 1 red or cancelled,
# 2 could not read the final state.
exit "$RUN_OK"
