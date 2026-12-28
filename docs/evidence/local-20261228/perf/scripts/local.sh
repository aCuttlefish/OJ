#!/usr/bin/env bash
# Temporary, isolated OJ backend stack for a single recording or controlled test.
# Invoke from repository workspace as bash work/perf/local.sh command [args...]
set -euo pipefail
umask 077
if ! (( $# )); then echo 'Provide a command to run while the four services are up.' >&2; exit 64; fi
P="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export WORK="$(mktemp -d "$P/Run-XXXXXXXX")"
OLDPATH="$PATH"; OLDLD="${LD_LIBRARY_PATH:-}"
source "$P/service-env.sh"
PY="$P/../tests/.venv/bin/python"
echo "[local] temporary data: $(basename "$WORK")"
PIDS=()
cleanup() {
  set +e
  for i in "${PIDS[@]}"; do kill -TERM "$i" 2>/dev/null; done
  if [[ -s "$WORK/db/postmaster.pid" ]]; then pg_ctl -D "$WORK/db" -m fast -w -t 10 stop >/dev/null 2>&1; fi
  wait 2>/dev/null
}
trap cleanup EXIT
export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
mqpass="$(openssl rand -hex 18)"
pgpass="$(openssl rand -hex 18)"
jwt="$(openssl rand -hex 32)"
internal="$(openssl rand -hex 25)"
epmd -daemon
(cd "$WORK"; export RABBITMQ_USER=demo RABBITMQ_PASSWORD="$mqpass"; exec bash "$P/rmq-start.sh") >"$WORK/rabbit.log" 2>&1 & PIDS+=($!)
redis-server --bind 127.0.0.1 --port 6379 --dir "$WORK" --appendonly no --save '' >"$WORK/redis.log" 2>&1 & PIDS+=($!)
printf '%s\n' "$pgpass" > "$WORK/pgpass"
initdb -D "$WORK/db" -L "$R/usr/share/postgresql/17" --encoding=UTF8 --locale=C --auth-local=trust --auth-host=scram-sha-256 --username=demo --pwfile="$WORK/pgpass" > "$WORK/init.log" 2>&1
rm -f "$WORK/pgpass"
pg_ctl -D "$WORK/db" -o "-h 127.0.0.1 -c unix_socket_directories= -p 5432 -c jit=off" -w -l "$WORK/database.log" start >>"$WORK/init.log"
PSQL=(env "PGPASSWORD=$pgpass" psql -X -v ON_ERROR_STOP=1 -h 127.0.0.1 -U demo -d postgres)
sed -e '/^SET behavior_compat_options/d' -e 's/ON DUPLICATE KEY UPDATE NOTHING/ON CONFLICT DO NOTHING/g' "$OJ_REPO/deploy/sql/init_opengauss.sql" | "${PSQL[@]}" >> "$WORK/init.log" 2>&1
echo "[local] PostgreSQL 17.12 | problems: $("${PSQL[@]}" -Atc 'SELECT COUNT(*) FROM problems') | Redis: $(redis-cli ping)"
for n in {1..120}; do
  if grep -q 'Server startup complete' "$WORK/rabbit.log"; then break; fi
  sleep .25
done
grep -q 'Server startup complete' "$WORK/rabbit.log" || { echo "RabbitMQ startup failed" >&2; exit 1; }
echo "[local] RabbitMQ 4.0.5 | ready"
SHARED=(env -i "PATH=$OLDPATH" "HOME=$WORK" NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost DISCOVERY_MODE=static "PROBLEM_SERVICE_URL=http://127.0.0.1:8081" PYTHONDONTWRITEBYTECODE=1 LANG=C.UTF-8)
DB=("OPENGAUSS_HOST=127.0.0.1" OPENGAUSS_DB=postgres OPENGAUSS_USER=demo "OPENGAUSS_PASSWORD=$pgpass" REDIS_HOST=127.0.0.1 GIN_MODE=release)
MQ=(RABBITMQ_HOST=127.0.0.1 RABBITMQ_USER=demo "RABBITMQ_PASSWORD=$mqpass" "INTERNAL_API_TOKEN=$internal")
"${SHARED[@]}" "${DB[@]}" "${MQ[@]}" SERVICE_PORT=8081 "$P/problem-submission" >"$WORK/problem.log" 2>&1 & PIDS+=($!)
"${SHARED[@]}" "${DB[@]}" SERVICE_PORT=8080 AI_AGENT_SERVICE_URL=http://127.0.0.1:8082 "JWT_SECRET=$jwt" "$P/gateway-auth" > "$WORK/gateway.log" 2>&1 & PIDS+=($!)
(cd "$OJ_REPO/services/judge-worker"; exec "${SHARED[@]}" "${MQ[@]}" SERVICE_PORT=8083 JUDGE_CONCURRENCY=1 "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port 8083) > "$WORK/judge.log" 2>&1 & PIDS+=($!)
(cd "$OJ_REPO/services/ai-agent"; exec "${SHARED[@]}" SERVICE_PORT=8082 "INTERNAL_API_TOKEN=$internal" REDIS_HOST=127.0.0.1 JUDGE_SERVICE_URL=http://127.0.0.1:8083 LLM_MOCK_MODE=true "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port 8082) > "$WORK/ai.log" 2>&1 & PIDS+=($!)
for port in 8080 8081 8082 8083; do
  for n in {1..80}; do
    if curl --noproxy '*' -sf -m2 "http://127.0.0.1:$port/health" | grep -Eq '"status"\s*:\s*"ok"'; then break; fi
    sleep .25
  done
  body="$(curl --noproxy '*' -fsS -m2 "http://127.0.0.1:$port/health")"
  echo "[local] $port $body"
  grep -Eq '"status"\s*:\s*"ok"' <<<"$body" || exit 1
done
echo '[local] ready | static discovery | AI mock | 1 worker'
export OJ_LOCAL_MQ_USER=demo OJ_LOCAL_MQ_PASSWORD="$mqpass"
export OJ_LOCAL_AI_PID="${PIDS[5]}" OJ_LOCAL_GATEWAY_PID="${PIDS[3]}" OJ_LOCAL_PROBLEM_PID="${PIDS[2]}" OJ_LOCAL_WORKER_PID="${PIDS[4]}"
PATH="$OLDPATH" LD_LIBRARY_PATH="$OLDLD" "$@"
