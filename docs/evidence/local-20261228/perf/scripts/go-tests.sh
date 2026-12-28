#!/usr/bin/env bash
# Run in the source checkout. Dependencies must have been downloaded first.
set -euo pipefail
export GOPROXY=off GOTOOLCHAIN=local
export GIN_MODE=release
go version
for service in gateway-auth problem-submission; do
  (
    cd "services/$service"
    echo "[$service] go test -mod=readonly -count=1 -v ./..."
    go test -mod=readonly -count=1 -v ./...
  )
done
