#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
source ../build/env.sh
proj=$(pwd)
printf '\033[1;32m--- 00   Host build   |   OJ 7f7b8b7   |   Linux / amd64 ---\033[0m\n'
printf '\n\033[1;36m$ cd ../repo/services/problem-submission\033[0m\n'
(
cd ../repo/services/problem-submission
printf '\n\033[1;36m$ go version\033[0m\n'
go version
printf '\n\033[1;36m$ CGO_ENABLED=0 go build -buildvcs=false -mod=readonly -trimpath -tags=nomsgpack \\\n   -ldflags="-s -w" -o ../../../engine/problem-submission ./cmd/server\033[0m\n'
CGO_ENABLED=0 go build -buildvcs=false -mod=readonly -trimpath -tags=nomsgpack -ldflags="-s -w" -o ../../../engine/problem-submission ./cmd/server
printf '\n\033[1;36m$ sha256sum ../../../engine/problem-submission\033[0m\n'
sha256sum ../../../engine/problem-submission
)
sleep 4
printf '\n\033[1;36m$ bash run.sh\033[0m\n'
exec bash run.sh
