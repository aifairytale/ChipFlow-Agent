#!/usr/bin/env bash
# Use an isolated official 0.5.1 tree and Go 1.24. No change to the running server here.
set -euo pipefail
src=$(realpath "${1:?pass official Coze 0.5.1 source directory}")
output=$(realpath -m "${2:?pass a new binary path}")
here=$(cd "$(dirname "$0")" && pwd)
test ! -e "$output" || { echo "Refusing to replace an existing binary" >&2; exit 1; }
go version | grep -q 'go1\.24\.' || { echo "Use Go 1.24.x" >&2; exit 1; }
python3 "$here/install.py" "$src"
cd "$src/backend"
gofmt -w domain/workflow/entity/node_meta.go domain/workflow/internal/canvas/adaptor/to_schema.go \
  domain/workflow/internal/nodes/externalagent/*.go
export CGO_ENABLED=0 GOMAXPROCS="${GOMAXPROCS:-2}"
go test -count=1 -vet=off -p 2 -mod=readonly ./domain/workflow/internal/nodes/externalagent
go build -mod=readonly -p 2 -ldflags='-s -w' -o "$output" main.go
sha256sum "$output"
