export ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PATH="$ROOT/go/bin:$ROOT/bin:$PATH"
export GOCACHE="$ROOT/cache" GOPATH="$ROOT/gopath" GOPROXY="https://proxy.golang.org"
export GOTOOLCHAIN=local
