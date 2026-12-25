# 部署外部 Agent 资源

使用 Coze Studio 0.5.1、Go 1.24 和现有 Compose 部署。激活脚本针对本机的 coze-server 和 coze-web 两个服务，要求已有 docker-compose.override.yml。请在没有运行中任务时激活。

## TeamoRouter 模型

大模型节点根据当前凭据识别 OpenAI Responses 和 Anthropic Messages。GPT-6.3 Astra 与 Claude Opus 5.6 的地址、思考强度、缓存、工具、图像、结构化输出和验收方法见 [TeamoRouter 接入说明](coze/native/TEAMOROUTER.md)。

## EasyEDA EPRJ3 插件 987

在「探索 → 工具插件 → 本地插件」中找到 `EasyEDA EPRJ3`，可按六个类别选用 54 个工具。与 EasyEDA CLI 共用下面的构建和部署流程，两个插件和节点技能分别绑定。执行 EPRJ3 工具需在当前空间导入并授权对应的 `easyeda-eprj3` 包。工具目录、快照传递和测试步骤见 [EasyEDA EPRJ3 使用说明](coze/native/EPRJ3.md)。

## EasyEDA CLI 插件 986

本构建包含 EasyEDA CLI 的 18 个规范工具及原来的 3 个兼容入口。模型节点在「工具」中选择 EasyEDA CLI 的具体操作。技能独立绑定，旧节点如需插件须手动补选。工作流也可以单独使用插件节点。详见[工具清单、文件接口和本机审核](coze/native/EASYEDA_CLI.md)。

更新前核对当前服务版本、工作流状态及 WSL 的 `chipflow/eda-cli/` 任务状态。在 Windows 的仓库根执行 `& .\backend\coze\native\start-runtime.ps1 -StatusOnly`，确认哪个执行器正在服务。执行器更新生效需要重启对应 Skills worker，单独更换 Go 二进制不会更新运行中的 Worker。首次部署先按以下配置启用只读工具，确认后按需开放会话及预审脚本。已有授权文件需保留并复核。

```bash
# WSL，在构建前备份，以下变量对应下文部署目录
COZE_ROOT=/opt/ai-local/coze-studio-0.5.1
(
set -euo pipefail
umask 077
mkdir -p "$COZE_ROOT/chipflow/eda-cli"
BACKUP=$(mktemp -d "$COZE_ROOT/chipflow/pre-cli-XXXXXXXX")
cp "$COZE_ROOT/docker/docker-compose.override.yml" "$BACKUP/override.yml"
docker exec coze-mysql sh -c 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysqldump -uroot --single-transaction --no-tablespaces opencoze workflow_draft' > "$BACKUP/workflow_draft.sql"
test -s "$BACKUP/workflow_draft.sql"
POLICY="$COZE_ROOT/chipflow/eda-cli/access.json"
if test -e "$POLICY"; then
  cp "$POLICY" "$BACKUP/access.json"
else
  printf '%s\n' '{"enabled":true,"levels":["read"],"interactive_review":false}' > "$POLICY"
fi
)
```

备份包含用户草稿或部署设置，放在私有目录内，禁止提交到仓库。当前客户端授权不足时，仍可通过 `runtime/start-skills.ps1 -StudioUser <账号> -Space <空间>` 单独启动不带 `-EdaCLI` 的 Skills 执行器，执行 `cli_detect`。如已有同一路径的运行进程，请先等待任务结束并正常停用旧执行器。日常一体化启动继续使用已配置的 `start-runtime.ps1`。

## 构建和加载后端

在 WSL 的仓库根目录运行下列命令。将 COZE_ROOT 指到实际 Compose 安装根目录。构建目录位于 WSL 文件系统。首次编译会占用较多内存、磁盘与时间，安装前准备好可靠的 Go 模块网络。由 Go 校验 go.sum，保持 `-mod=readonly`。

```bash
set -euo pipefail
CF="$PWD"
COZE_ROOT=/opt/ai-local/coze-studio-0.5.1
mkdir -p "$COZE_ROOT/chipflow"
BUILD=$(mktemp -d "$COZE_ROOT/chipflow/build-XXXXXXXX")
cd "$BUILD"
curl --fail --location --output coze.tar.gz https://codeload.github.com/coze-dev/coze-studio/tar.gz/refs/tags/v0.5.1
echo 'd82effac5d334abe2c206a1c14fa6e8eecfc035a036ff96035f07d2420f660a5  coze.tar.gz' | sha256sum -c -
tar -xzf coze.tar.gz
go version
bash "$CF/backend/coze/native/build.sh" "$BUILD/coze-studio-0.5.1" "$BUILD/opencoze"
# 本机 Compose 使用 Milvus。冷启动前确认依赖可用，避免新旧版同时因依赖超时而退出。
for name in coze-milvus coze-etcd coze-mysql coze-redis coze-minio coze-elasticsearch coze-nsqd; do
  test "$(docker inspect --format '{{.State.Health.Status}}' "$name")" = healthy
done
docker exec coze-milvus curl -fsS http://localhost:9091/healthz
# 新的公开页面与脚本需要允许容器内 nginx 读取。凭据和备份由激活脚本单独限制权限。
(umask 022 && python3 -B "$CF/backend/coze/native/activate.py" "$COZE_ROOT/docker" "$BUILD/opencoze")
```


脚本备份 override 到 chipflow/releases，重建 Web 和 Server。后端二进制和带资源库入口的页面以只读方式挂载。回退时将对应的 override 备份还原为 docker/docker-compose.override.yml，在 docker 目录执行以下命令。

```bash
docker compose up -d --no-deps --pull never --force-recreate coze-server coze-web
```

## 存储和网络

资源按用户及空间保存在 chipflow/agents。将 chipflow/agent.key 与加密数据分开备份。密钥丢失后无法读取已有资源。宿主机管理员和后端进程能够读取凭据。仅向可信服务发送任务。

默认仅连接公网 IPv4 HTTPS。内网服务需在 coze-server 的 environment 中设置 CHIPFLOW_A2A_ORIGINS，以逗号分隔精确来源，例如 https://agent.internal:9443。配置后重新创建容器。HTTP 明文传输仅适合隔离测试。容器内的 localhost 指容器自身。

## 可选的 Codex 服务

激活时可追加 `--codex-origin http://172.18.0.1:19094`，地址应使用 coze-server 的实际 Docker 网关。激活后从 Windows 仓库根目录运行以下命令。注册脚本会读取 WSL 的本机服务凭据，登录 Coze，创建 Codex 资源和专用测试草稿，并消耗一次 Codex 调用。已注册时仅启动服务即可。不要对非可信的共享实例执行。

```powershell
# 仅需普通 A2A 时使用下列命令。要使用本机技能，请改用后文的一体化启动脚本。
.\backend\coze\native\start-codex.ps1
python backend/coze/codex_demo.py $SpaceId $ProjectId
```

外部 Agent 节点可选独立会话、工作流共享会话或持久会话。使用「会话管理」配置范围，点击服务名称旁的齿轮设置模型与思考强度。详见[并行分支、历史变量和参数说明](coze/native/SESSIONS.md)。更新 A2A 服务端代码后，请重新启动原服务，确保 Agent Card 能力与节点设置一致。

## 可选的硬件评审模板

在仓库根目录安装 backend/requirements.txt 中的依赖。从资源库点击「复制资源 ID」取得 32 位资源 ID，以以下命令创建新的 A2A 草稿。模板会将需求、架构、接口、风险和库存发送给绑定服务。运行前应确认数据共享范围。模板还依赖模型和库存查询网络。

```powershell
$scope = @("--space", $SpaceId, "--project", $ProjectId)
python backend/coze/deploy.py save @scope --resource $ResourceId
python backend/coze/deploy.py run @scope --input backend/fixtures/badge.txt
```

使用独立的 a2a-draft 状态文件。再次保存会替换该模板草稿并备份旧画布。既有本地设计草稿不会自动迁移。旧版 verify_run.py 和库存复查只适用于历史设计产物。

## DeepSeek Flash 图片输入

激活时会更新模型模板中的 `deepseek-flash` 图片能力。已注册的实例单独保存在 MySQL 的 `model_instance`。检查目标实例的模型标识和名称后，可对本机实例执行以下更新，其他安装需要改用对应 ID。

```sql
UPDATE model_instance SET capability=JSON_SET(capability,'$.image_understanding',CAST('true' AS JSON),'$.support_multi_modal',CAST('true' AS JSON)) WHERE id=100002 AND display_info->>'$.name'='DeepSeek Flash' AND deleted_at IS NULL;
SELECT id,capability FROM model_instance WHERE id=100002;
```

重启 coze-server 后，在视觉理解输入中上传图片，命名为 picture，并在用户提示词中引用 `{{picture}}`。图文请求经 DeepSeek 的 OpenAI 兼容接口发送到该实例配置的地址。外部 Agent 的图片随 A2A 请求发送给选定服务。请仅上传允许相应服务处理的图片。


## Skills 执行器与本机工具

本机 EDA 工作流请按 [Windows 本机运行指南](coze/native/runtime/README.md) 准备依赖，再运行 `backend/coze/native/start-runtime.ps1`，首次指定 `-StudioUser`、`-Space`、`-EdaCLI` 和 `-Remember`。不要同时运行上面的独立 A2A 启动命令。已启动旧服务的用户请先核实进程并等待现有任务退出。后续双击仓库根目录的 `coze-start.cmd` 即可启动 Coze 和两项本机服务。直接启动 Docker 容器时，另执行一次 `start-runtime.ps1`。

大模型节点通过现有技能工具访问 Windows 执行器。本机 Codex A2A 直接加载已绑定的平台技能，使用任务内的本机工具。普通第三方 A2A 不能调用 Windows 执行器。需要隔离运行普通脚本时，另行构建离线镜像。

备份恢复要一起保留 chipflow/agent.key、chipflow/agents 下的资源和记录，以及 Coze 文件存储中的 skill-artifacts。历史下载链接依赖同一个 Coze 用户、空间和技能 ID。不要将密钥加入代码仓库。
