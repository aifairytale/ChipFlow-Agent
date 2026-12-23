# 在本地接入现有 Coze Studio

## 前提

本流程基于 Windows 用户会话、WSL2 中的 Coze Studio 0.5.1 Compose 部署和同机嘉立创 EDA 专业版。部署脚本只针对已有的 `coze-server` 服务。先确认本机能登录并运行 DeepSeek 节点。Python 节点需能导入 httpx 并访问嘉立创国内贴片目录。本次使用可信人员专用的 Local Python 实例。沙箱模式或其他 Coze 版本需单独验证。

| 组件 | 实测版本或来源 | 作用 |
|---|---|---|
| Windows Python | 3.11 | 桥接进程、部署和复验 |
| Coze Python | 3.12.11，httpx 0.28.1 | 画布库存、核验节点 |
| Node.js | 22.23.1 | 官方 EPRJ3 脚本和客户端 API |
| 嘉立创 EDA 专业版 | lceda-pro 4.1.126 | 器件解析、文档同步、DRC |
| [Coze Studio](https://github.com/coze-dev/coze-studio/tree/v0.5.1) | v0.5.1，Apache-2.0 | Go 节点和工作流编译 |
| Go | linux/amd64 1.24.13 | 使用仓库指定的 1.24 工具链编译 |
| [easyeda-eprj3-skill](https://github.com/easyeda/easyeda-eprj3-skill/tree/93c2598e19ca433f833a32ad727aaaf3543c37ac) | 93c2598，MIT | design.json、build、netcheck |
| [easyeda-format-skill](https://github.com/easyeda/easyeda-format-skill/tree/dd668f5ba5148365c89df0b45d5afc5e60ce8404) | dd668f5，MIT | 工程字段 |
| [easyeda-client-cli](https://github.com/easyeda/easyeda-client-cli/tree/5452c638fca802ea29e27277479a56d869feb10a) | 5452c63 | CLI 使用说明 |
| [easyeda-api-skill](https://github.com/easyeda/easyeda-api-skill/tree/0a4d671b3df9bcb5c305d32cca30452854be6697) | 0a4d671 | 客户端 API 文档 |

后两项快照根目录未见单独的 LICENSE 文件。只在本地临时目录拉取参考资料，未将上游源码、可执行文件和客户工程打包到本仓库。适配代码与上游分开管理。

## 准备 Windows

从当前仓库根目录启动 PowerShell。现有 Python 环境若已安装 requests，可跳过创建新环境。用当前用户登录 lceda-pro 和 Codex。启用 DSH 时先配置本机 DeepSeek Harness 的 headless profile。

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend/requirements.txt
.\backend\fetch-upstream.ps1
lceda-pro --version
node --version
codex login status
python -m unittest discover -s backend/tests -v
```

`fetch-upstream.ps1` 只使用官方远端和指定提交。发现已存在的快照被修改或版本不同会停止并保留现场。不要把其他工程的同名文件复制到这些目录。

## 构建和加载后端

在 WSL 的仓库根目录运行下列命令。将 COZE_ROOT 指到实际 Compose 安装根目录。构建目录位于 WSL 文件系统。首次编译会占用较多内存、磁盘与时间，安装前准备好可靠的 Go 模块网络。由 Go 校验 go.sum，保持 `-mod=readonly`。

```bash
set -euo pipefail
CF="$PWD"
COZE_ROOT=/opt/ai-local/coze-studio-0.5.1
mkdir -p "$COZE_ROOT/chipflow" "$CF/.runtime/queue"
BUILD=$(mktemp -d "$COZE_ROOT/chipflow/build-XXXXXXXX")
cd "$BUILD"
curl --fail --location --output coze.tar.gz https://codeload.github.com/coze-dev/coze-studio/tar.gz/refs/tags/v0.5.1
echo 'd82effac5d334abe2c206a1c14fa6e8eecfc035a036ff96035f07d2420f660a5  coze.tar.gz' | sha256sum -c -
tar -xzf coze.tar.gz
go version
bash "$CF/backend/coze/native/build.sh" "$BUILD/coze-studio-0.5.1" "$BUILD/opencoze"
python3 "$CF/backend/coze/native/activate.py" "$COZE_ROOT/docker" "$BUILD/opencoze" "$CF/.runtime/queue"
```

`install.py` 在单独的上游树中加入 ExternalAgent 元数据、适配器和节点包。原版镜像文件保持不变。`activate.py` 适配当前实例中已有的 override 和服务名，先在 `chipflow/releases/` 保存仅本机可读的 override 备份，再将版本化二进制只读挂载到 `/app/opencoze`。Windows 的 `.runtime/queue` 挂载到 `/opt/chipflow-tasks`。脚本验证 Compose 的最终挂载配置，只重建 coze-server。端口未就绪则尝试恢复备份。更新时先等待已有任务结束。

回退时将脚本打印的备份复制回原路径，运行下列命令。回退会让带有 ExternalAgent 标记的节点报错，其他工作流仍走其原有适配器。

```bash
cd "$COZE_ROOT/docker"
cp -- "$BACKUP_FILE" docker-compose.override.yml
docker compose config -q
docker compose up -d --no-deps --pull never --force-recreate coze-server
```

## 安装画布和试跑

下列命令在 Windows 的仓库根目录执行。将变量设置为本机工作空间和项目编号。默认使用本机已有的 DeepSeek Flash 模型配置，如编号不同请在 save 时设置 `--model` 和 `--model-name`。账号密码由控制台临时输入，不会写入仓库。Coze 重新登录可能使之前的监控会话失效。此时用执行编号恢复查询，无需重复运行模型。

```powershell
.\backend\start-bridge.ps1
$scope = @('--space', $SpaceId, '--project', $ProjectId)
python backend/coze/deploy.py save @scope
python backend/coze/deploy.py inspect @scope
python backend/coze/deploy.py run @scope --agent codex
python backend/coze/deploy.py run @scope --input backend/fixtures/divider.txt
```

`save` 首次创建专属草稿，后续读取 `.runtime/draft-<space>-<project>.txt`，同时核对名称、项目和空间。保存前备份当前画布到本机，保存后回读实际 schema。此命令会更新该草稿，用户在页面做了编辑时请先核对差异。创建接口超时后，先从项目核对实际生成的 ID，避免重复建稿。切勿将其他工作流的 ID 填入记录文件。

```powershell
python backend/coze/deploy.py status @scope --execution $ExecutionId
python backend/verify_run.py $ExecutionId --bundle --reopen
```

复验脚本要求有设计候选并正确保留评审状态，检查运行节点、需求摘要哈希、文件摘要、库存、器件用量、原理图和 PCB 一致性等。它接受真实存在的 DRC 失败报告，将结果打印出来。终端退出 0 代表闭环证据相互吻合，制造放行仍需单独评审。

选用 `--reopen` 会把刚生成并校验过的压缩包解压至新目录，独立运行官方 netcheck，启动临时 lceda-pro 会话回读图页、器件和铜层，然后关闭本次会话。该选项包含打包操作，不会重跑模型或查料。省略它则只做本地数据检查和打包。

## 只复查原 BOM 的库存

运行完成后，如果供应商页面临时不可用，或评审前需要更新数量，可单独运行库存节点。`$TaskId` 使用结束节点返回的 32 位任务号。`$ExecutionId` 为原设计工作流的执行编号，`$StockExecutionId` 为这次单节点复查返回的编号。

```powershell
python backend/coze/deploy.py stock @scope --task $TaskId
python backend/verify_run.py $ExecutionId --bundle --stock-execution $StockExecutionId --reopen
```

第一次命令通过 Coze 的 `nodeDebug` 仅执行库存 Python 节点，不调用模型和 EDA。第二次命令校验设计源哈希、任务号、需求和 BOM 的原始料号，将复查单加入本地评审 ZIP。原任务目录不变。命中十分钟缓存时，结果保留实际查询时刻。只有旧记录时显示未核实。复查不会用另一个型号自动覆盖设计。
