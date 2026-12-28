#!/usr/bin/env bash
# Prepare an isolated Debian 13 amd64 test directory, without modifying the checkout.
set -euo pipefail
umask 077
if [[ $# != 2 || -e "$2" || $EUID -eq 0 ]]; then
  echo 'Usage (non-root): bash prepare.sh /path/to/OJ /new/test-directory' >&2
  exit 64
fi
SRC="$(cd "$1" && pwd)"
HERE="$(cd "$(dirname "$0")" && pwd)"
test -f "$SRC/deploy/sql/init_opengauss.sql"
mkdir -p "$2"
D="$(cd "$2" && pwd)"
mkdir -p "$D/perf/bin" "$D/perf/root" "$D/build" "$D/tests" "$D/downloads"
ln -s "$SRC" "$D/repo"
cp "$HERE/"*.sh "$HERE/"*.py "$D/perf/"
cd "$D/downloads"
curl -fSsL --retry 2 -o go.tgz https://go.dev/dl/go1.22.12.linux-amd64.tar.gz
echo '4fa4f869b0f7fc6bb1eb2660e74657fbf04cdd290b5aef905585c86051b34d43  go.tgz' | sha256sum -c -
tar -xzf go.tgz -C "$D/build"
while read -r sha name; do
  test -n "$name" || continue
  package="$(basename "$name")"
  curl -fSs --retry 2 -o "$package" "https://deb.debian.org/debian/$name"
  echo "$sha  $package" | sha256sum -c -
  dpkg-deb -x "$package" "$D/perf/root"
done <"$HERE/debian.sha256"
sed 's|ROOTDIR=/usr/lib/erlang|ROOTDIR="$ERL_ROOTDIR"|' "$D/perf/root/usr/lib/erlang/bin/erl" > "$D/perf/bin/erl"
chmod +x "$D/perf/bin/erl"
export PATH="$D/build/go/bin:$PATH" GOPATH="$D/perf/.gopath" GOCACHE="$D/perf/.gocache"
export GOPROXY=https://proxy.golang.org GOTOOLCHAIN=local
for service in gateway-auth problem-submission; do
  (
    cd "$D/repo/services/$service"
    go mod download
    GOPROXY=off go build -mod=readonly -buildvcs=false -o "$D/perf/$service" ./cmd/server
  )
done
(
  cd "$D/repo"
  bash "$D/perf/go-tests.sh"
)
python3 -m venv "$D/tests/.venv"
"$D/tests/.venv/bin/python" -m pip install -r "$HERE/requirements.txt"
echo "Prepared $D/perf"
