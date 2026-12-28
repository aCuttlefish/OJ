#!/usr/bin/env bash
# Run in a local test checkout. The probe never contacts a real model.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "${OJ_ROOT:-$here/../repo}" && pwd)"
venv="${OJ_VENV:-$here/.venv}"
if [[ ! -x "$venv/bin/python" ]]; then
  printf '%s\n' 'Set OJ_VENV to the venv with both services’ development dependencies.' >&2
  exit 1
fi
venv="$(cd "$venv" && pwd)"
sandbox=(env -i HOME=/tmp LANG=C.UTF-8 "PATH=$venv/bin:/usr/bin:/bin" PYTHONDONTWRITEBYTECODE=1)
run_service() (
  cd "$repo/services/$1"
  printf 'services/%s\n' "$1"
  printf '%s\n' '$ python -m pytest -q -p no:cacheprovider --disable-warnings tests'
  "${sandbox[@]}" python -m pytest -q -p no:cacheprovider --disable-warnings tests
)
case "${1:-all}" in
  ai-agent|judge-worker) run_service "$1";;
  probe|full)
    extra=(--repeat 3)
    [[ "$1" != full ]] || extra=(--repeat 10 --with-default-timeout)
    out="$(mktemp -d "$here/retest-XXXXXXXX")"
    "${sandbox[@]}" python -u "$here/fault_probe.py" "$repo" --out "$out" "${extra[@]}"
    printf 'CSV and sample SSE saved in %s/\n' "${out##*/}"
    ;;
  all)
    run_service ai-agent
    run_service judge-worker
    ;;
  *) echo 'Usage: replay.sh [all|ai-agent|judge-worker|probe|full]' >&2; exit 2;;
esac
