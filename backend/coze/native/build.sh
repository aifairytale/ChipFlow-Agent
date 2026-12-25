#!/usr/bin/env bash
# Use an isolated official 0.5.1 tree and Go 1.24. No change to the running server here.
set -euo pipefail
src=$(realpath "${1:?pass official Coze 0.5.1 source directory}")
output=$(realpath -m "${2:?pass a new binary path}")
here=$(cd "$(dirname "$0")" && pwd)
test ! -e "$output" || { echo "Refusing to replace an existing binary" >&2; exit 1; }
go version | grep -q 'go1\.24\.' || { echo "Use Go 1.24.x" >&2; exit 1; }
python3 -B "$here/generate_cli.py" --check
python3 -B "$here/install.py" "$src"
cd "$src/backend"
gofmt -w api/router/external_agents.go domain/workflow/entity/vo/agent_settings.go domain/workflow/internal/execute/{context,callback,eda_scope}.go \
  application/workflow/init.go domain/externalagents/*.go domain/plugin/conf/load_plugin.go domain/plugin/service/tool/{eda_plugin,eprj3_plugin,invocation_args}.go domain/plugin/conf/eprj3_test.go \
  domain/workflow/{plugin/plugin,internal/nodes/plugin/plugin}.go domain/workflow/internal/nodes/llm/{prompt,skill_tools,eda_tools,eda_tools_test,eda_live_test,eda_catalog_test,plugin}.go domain/workflow/entity/node_meta.go domain/workflow/internal/canvas/adaptor/to_schema.go \
  domain/workflow/internal/nodes/externalagent/*.go domain/workflow/internal/nodes/llm/llm.go domain/workflow/entity/vo/canvas.go bizpkg/llm/modelbuilder/{flash,flash_options,flash_options_test,deepseek,llm_params}.go domain/workflow/entity/vo/modelmgr.go
export CGO_ENABLED=0 GOMAXPROCS="${GOMAXPROCS:-2}"
gofmt -w bizpkg/config/modelmgr/teamo_*.go bizpkg/llm/modelbuilder/{teamo_*,model_builder}.go domain/workflow/internal/nodes/llm/teamo_*.go application/modelmgr/modelmgr.go
go test -count=1 -vet=off -p 2 -mod=readonly ./bizpkg/config/modelmgr -run TestProvider
go test -count=1 -vet=off -p 2 -mod=readonly ./bizpkg/llm/modelbuilder -run 'TestFlashOptions|TestTeamo'
go test -count=1 -vet=off -p 2 -mod=readonly ./domain/externalagents ./domain/workflow/internal/nodes/externalagent
go test -count=1 -vet=off -p 2 -mod=readonly ./domain/workflow/internal/nodes/llm -run 'TestCLI|TestTeamo'
go test -count=1 -vet=off -p 2 -mod=readonly ./domain/plugin/conf -run TestEPRJ3
go build -mod=readonly -p 2 -ldflags='-s -w' -o "$output" main.go
sha256sum "$output"
