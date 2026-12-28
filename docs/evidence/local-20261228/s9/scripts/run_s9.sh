#!/usr/bin/env bash
# Requires the disposable local stack from perf/scripts/prepare.sh.
set -euo pipefail
umask 077
if [[ $# -ne 2 || -e "$2" ]]; then
  echo 'Usage: bash run_s9.sh /prepared/perf /new/output-directory' >&2
  exit 64
fi
SRC_STACK="$(cd "$1" && pwd)"
HERE="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$2"
export S9_OUT="$(cd "$2" && pwd)"
session="$(mktemp -d "$(dirname "$S9_OUT")/s9-tmp-XXXXXXXX")"
trap 'rm -rf -- "$session"' EXIT
mkdir "$session/perf"
for item in local.sh service-env.sh rmq-start.sh; do
  cp "$SRC_STACK/$item" "$session/perf/"
done
for item in root bin gateway-auth problem-submission; do
  ln -s "$SRC_STACK/$item" "$session/perf/$item"
done
for item in repo tests; do
  ln -s "$SRC_STACK/../$item" "$session/$item"
done
export PYTHONDONTWRITEBYTECODE=1
replace_ai() {
  local build="$1" origin="$2" old
  old="${PIDS[5]}"
  kill -TERM "$old"
  wait "$old" || true
  echo "Stopped local ai-agent PID $old"
  (cd "$origin"
    exec "${SHARED[@]}" SERVICE_PORT=8082 "INTERNAL_API_TOKEN=$internal" REDIS_HOST=127.0.0.1 JUDGE_SERVICE_URL=http://127.0.0.1:8083 LLM_MOCK_MODE=true "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port 8082) >"$WORK/ai-$build.log" 2>&1 &
  PIDS[5]=$!
  export OJ_LOCAL_AI_PID="${PIDS[5]}"
  "$PY" "$HERE/check_stage.py" "$build"
}
check_versions() {
  "$PY" "$HERE/check_stage.py" A
  replace_ai B "$WORK/ai_B"
  replace_ai A2 "$OJ_REPO/services/ai-agent"
  "$PY" "$HERE/verify_s9.py" "$S9_OUT"
}
(
  source "$session/perf/local.sh" check_versions
) | tee "$S9_OUT/run.log"
