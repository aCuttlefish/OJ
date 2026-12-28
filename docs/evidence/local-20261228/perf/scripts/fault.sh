#!/bin/bash
# Called only with the temporary local.sh stack. No external PID, host or token inputs.
set -euo pipefail
ulimit -c 0
HERE="$(cd "$(dirname "$0")" && pwd)"
case "${1:-}" in
  s3|s6) SCENARIO="$1" ;;
  *) echo "Use: bash fault.sh s3  OR  bash fault.sh s6"; exit 64 ;;
esac
run_fault() {
  local oldpid="${PIDS[5]}"
  local -a ai_args
  "$PY" "$P/fault.py" before "$SCENARIO"
  kill -TERM "$oldpid"
  wait "$oldpid" || true
  echo "ai-agent PID $oldpid exited"
  if [[ "$SCENARIO" = s3 ]]; then
    "$PY" "$P/fault.py" during s3
    ai_args=(LLM_MOCK_MODE=true)
  else
    ai_args=(LLM_MOCK_MODE=false LLM_BASE_URL=http://127.0.0.1:18082/v1 LLM_API_KEY="$(openssl rand -hex 16)")
  fi
  (cd "$OJ_REPO/services/ai-agent"
    exec "${SHARED[@]}" SERVICE_PORT=8082 "INTERNAL_API_TOKEN=$internal" REDIS_HOST=127.0.0.1 JUDGE_SERVICE_URL=http://127.0.0.1:8083 "${ai_args[@]}" "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port 8082) > "$WORK/ai-restart.log" 2>&1 &
  PIDS[5]=$!
  export OJ_LOCAL_AI_PID="${PIDS[5]}"
  "$PY" "$P/fault.py" after "$SCENARIO"
  rm -f "$WORK/auth.tmp"
}
source "$HERE/local.sh" run_fault
