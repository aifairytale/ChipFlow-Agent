#!/usr/bin/env bash
# Opt in to real, billable Studio model requests. The Windows executor is a fake.
set -euo pipefail
umask 077
src=$(realpath "${1:?pass patched Coze 0.5.1 source root}")
model=${2:?pass the enabled Studio model ID}
output=$(realpath -m "${3:?pass a new output JSON file}")
here=$(cd "$(dirname "$0")" && pwd)
package=${4:-"$here/../../../.runtime/easyeda-packages/easyeda-cli-skill.zip"}
cases=${CHIPFLOW_CLI_CASES:-}
[[ "$model" =~ ^[1-9][0-9]*$ && -f "$package" && ! -e "$output" ]]
[[ -z "$cases" || "$cases" =~ ^[1-9][0-9]*(,[1-9][0-9]*)*$ ]]
cd "$src/backend"
tmp=$(mktemp -d)
container_dir=""
cleanup() {
    if [[ "$container_dir" == /tmp/cf-cli-???????? ]]; then
        docker exec coze-server sh -c 'cd "$1" && rm -f cli-acceptance cli_cases.json easyeda-policy.json easyeda-cli-skill.zip results.json && cd / && rmdir "$1"' sh "$container_dir" || true
    fi
    rm -f "$tmp/cli-acceptance" "$tmp/run.log"
    rmdir "$tmp"
}
trap cleanup EXIT
export CGO_ENABLED=0 GOMAXPROCS=2
go test -tags cliacceptance -vet=off -mod=readonly -p 1 -c -ldflags='-s -w' -o "$tmp/cli-acceptance" ./domain/workflow/internal/nodes/llm
container_dir=$(docker exec coze-server mktemp -d /tmp/cf-cli-XXXXXXXX)
[[ "$container_dir" == /tmp/cf-cli-???????? ]]
for file in "$tmp/cli-acceptance" "$here/cli_cases.json" "$here/runtime/easyeda-policy.json"; do
    docker cp "$file" "coze-server:$container_dir/"
done
docker cp "$package" "coze-server:$container_dir/easyeda-cli-skill.zip"
rc=0
docker exec -w /app -e CHIPFLOW_CLI_LIVE="$container_dir" -e CHIPFLOW_CLI_MODEL="$model" \
    -e CHIPFLOW_CLI_CASES="$cases" coze-server "$container_dir/cli-acceptance" \
    -test.v -test.timeout=30m -test.run '^TestCLILive$' > "$tmp/run.log" 2>&1 || rc=$?
grep -aE 'eda_live_test\.go:|^(PASS|FAIL|--- (FAIL|PASS))' "$tmp/run.log" | tail -16 || true
docker cp "coze-server:$container_dir/results.json" "$output"
exit "$rc"
