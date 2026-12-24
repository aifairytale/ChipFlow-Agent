# Coze 专属 DeepSeek Harness

在工作流的「外部 Agent」中选择 **DSH**，点击资源名称右侧的齿轮设置思考强度和权限。系统提示词填写角色、规则和要求，用户提示词填写本次任务。两个编辑框都支持输入变量，如 `{{part}}`。切换到 Codex 时仅保留用户提示词，清除 DSH 专属参数和系统提示词。

## 执行权限

进入外部 Agent 节点的齿轮，选择「自定义」。DSH 的[权限预设](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/interaction/permission-presets/README.zh.md)使用沙箱模式和审批策略。节点还会为每次任务单独生成工具白名单和插件配置。授权只作用于这个节点的本次调用。

| 权限预设 | 沙箱模式 | 默认可用范围 |
| --- | --- | --- |
| 精简（默认） | 只读 `read-only` | 读取、搜索、图片、已绑定技能的文档、待办事项 |
| 标准 | 工作区读写 `workspace-write` | 增加写入、编辑、补丁、PowerShell 和已授权技能的本机入口 |
| 完全权限 | 完全访问 `danger-full-access` | 使用当前 Windows 账号权限，可能影响工作区外的文件 |
| 自定义 | 初始为只读 | 按下面五组分别选择 |

### 自定义

| 分组 | 可设置的权限 | 生效范围 |
| --- | --- | --- |
| 文件系统 | 只读、工作区读写、完全访问，可分别开关读取、图片、查找、搜索、写入、编辑、补丁 | 工作区读写含任务目录与产物目录。可添加最多 16 个已存在的本机绝对目录。额外目录只对 Windows 文件工具生效，受限终端不继承 |
| 终端 | PowerShell、允许后台运行、超时后转入后台 | 后两项需要启用后台任务。终端可调用本机程序和网络 |
| 技能 | 技能加载、脚本执行、本机运行 | 仅加载此节点绑定的技能。脚本和本机运行需要可写沙箱，仍受技能包自身授权约束。本机运行与本机技能服务中的 `run_eda` 同步 |
| MCP 服务 | 选择服务并逐个勾选工具 | 未选工具的服务不启动。服务使用自身的权限，可能有外部副作用 |
| 智能体 | 子智能体、派生、并行任务、列出、等待、消息、中断、团队任务、待办事项、后台任务 | 子智能体活跃上限默认 8，深度默认 1，后台并发默认 10，任务随节点结束而清理 |

文件工具开关控制可调用的工具。沙箱读写政策、终端、外部服务和 Coze 工具各有自己的作用范围。只读限制写入，不保证所有文件都不可读。关闭技能脚本入口后，单独授予的终端仍可运行其他命令。请只向可信任务授予完全访问和具有写入能力的外部服务。参见 [DSH 沙箱策略](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/sandbox/sandbox-policy/README.zh.md)。

**自动执行**适用于全部预设。DSH 统一使用 [审批策略](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/interaction/user-approval/README.zh.md)中的 `never`。已授予的操作直接运行，需要额外权限时直接拒绝。旧节点曾选「需要审批」也采用这条规则。此前停用全部工具的节点仍保持停用，只有用户手动恢复才重新开放。

**允许联网**独立于权限预设，默认不勾选。勾选后启用 `web_search` 和 `web_fetch`。模型请求、Coze 工具、MCP、终端和脚本的网络访问不受此开关限制。

**思考强度**按 [DeepSeek 参数](https://api-docs.deepseek.com/guides/thinking_mode/) 映射为直觉（关闭）、低（low，节点默认）、中（high）、高（max）。点击「恢复默认值」回到精简、低、自动执行、未勾选联网及自动工具上限，保留提示词和会话配置。

旧节点保留已设置的思考强度。旧版只读分析和资料提取映射到精简。工程编辑、本机 EDA 和旧版自定义节点保留先前的工具选择。系统提示词由节点单独设置。

### 登记 MCP 服务

在项目根目录的 `.runtime/dsh-mcp.json` 中登记可信服务，再重新打开节点。浏览器只获取服务名和工具名，工作流只保存所选名称。以下为格式示例，使用时应替换为自己的服务地址和真实工具名。

```json
{
  "servers": {
    "docs": {
      "transport": "streamable-http",
      "url": "https://tools.example.com/mcp",
      "tools": ["lookup", "index"]
    }
  }
}
```

网络服务使用 HTTPS，回环地址也支持 HTTP。可用 `headers` 设置凭据。本机进程服务使用 `stdio`、Windows 绝对路径 `command`、参数数组 `args` 和 `tools`，可选 `cwd` 和 `env`。请勿提交含凭据的配置。内置的本机技能服务按任务挂载，无需手动登记。项目不会导入个人 DSH 的服务。

### 检查 EDA 客户端

1. 启动嘉立创 EDA 专业版。在 DSH 节点选择「标准」，或在「自定义」中选择「工作区读写」并开启「技能加载」与「本机运行」。若还要执行包内脚本，另行开启「脚本执行」。此检查无需启用 PowerShell。
2. 在「技能」中绑定已获 Windows 授权的 `easyeda-cli`。无需额外绑定工具插件。
3. 输入「使用 easyeda-cli 和 run_eda 执行一次 lceda-pro doctor。报告退出码、connected、versionMatch 和 bridgeVersion，勿改动工程。」点击节点试运行。
4. 正常情况下退出码为 0，`value.connected` 和 `value.versionMatch` 均为 true。若连接失败，请检查桌面客户端状态、CLI 路径和版本。若无工具，检查 Profile、技能的本机授权及 [包版本清单](runtime/easyeda-policy.json)。

桌面工具由 Coze 按技能授权挂载。DSH 通过任务专属的 stdio MCP 调用 [Windows 适配器](runtime/codex_eda.py)。它核对本次选择的技能、包哈希和入口，再由 [Windows 执行器](runtime/windows_runtime.py) 在桌面用户环境中调用 CLI 或脚本。请勿从 DSH 通用终端启动 EDA 客户端。终端使用临时用户目录，客户端可能因无法创建 `Documents\LCEDA-Pro` 而弹出权限错误。

## 安装与运行边界

- [官方桌面图标](https://github.com/deepseek-ai/deepseek-harness/blob/e018ed8b99eca2bef24dcd5299146e4e9ab002c4/apps/desktop/resources/icon.svg) 仅用于标识 DSH 资源。保留用户上传的自定义图标。图标随页面打包，无需联网加载。
- 参照本机安装版本的 `dsh-sdk-app` 和 `dsh-sdk-protocol`，通过 DSH 的 headless 组合包和任务配置传递权限、推理与系统提示词。系统提示词经 `system-prompt.personaPrefix` 进入系统消息。

- 本机使用 `D:\ChipFlow-Studio\DSH` 下单独安装的 [官方 DSH CLI](https://github.com/deepseek-ai/deepseek-harness) 和 Node.js。版本固定在 [install_dsh.py](install_dsh.py)。启动时用绝对路径，安装和运行均无需全局 dsh。
- Coze 后端通过 Docker 网关端口 19095 访问 WSL 的 A2A 1.0 服务。服务校验身份、空间和一次性任务标识，按需启动独立 Windows 进程。每次任务都有自己的工作目录、用户目录、`DSH_HOME`、`DSH_AGENTS_HOME` 和临时 Profile。结束或取消后清理工作目录，非空交付文件留在 `D:\ChipFlow-Studio\DSH\outputs\<任务 ID>\`。
- 使用 Coze 中已启用的 DeepSeek 模型，按 `deepseek-v4-flash`、`deepseek-flash`、`deepseek-v4-pro`、`deepseek-v4-flash-vision-exp` 的顺序选择。修改供应商配置后，新任务重新读取。自定义 HTTPS 地址需提供兼容的 Messages 接口。
- DSH 只获得任务临时凭据，通过本机 127.0.0.1 的 19096 端口转发模型请求。Coze 后端核对模型并添加真实 API 密钥。技能内容、输入和工具返回值可能随请求发送给供应商。节点显示的 A2A Token 数不足以判断实际用量。
- 历史由 [Coze 节点会话管理](SESSIONS.md) 控制。切换 Profile 不会自动清空已选择的持久会话。如需隔离上下文，请选择独立会话或不同会话标识。
- 这里隔离的是安装、配置和任务数据。进程仍使用当前 Windows 账号，授权的桌面操作可能影响真实客户端。仅向可信任务开放文件写入和桌面操作。Codex 的完全访问设置不会套用到 DSH。

## 日常启停

用项目根目录的 `coze-start.cmd` 与 `coze-stop.cmd` 统一启停。只需检查状态时，从项目根目录运行以下 PowerShell 命令。

```powershell
.\backend\coze\native\start-runtime.ps1 -StatusOnly
```

日志位于项目 `.runtime\dsh-a2a-*.log` 和 `.err`。正常空闲时仅 A2A 服务常驻，DSH CLI 随任务启动。请勿公开 `.runtime`、WSL 的 `dsh.token` 或 `agent.key`。

## 维护与复测

当前实例已安装并登记。仅在新部署中需要以下步骤。

1. 在 Windows x64 上准备当前账号独享的空目录。使用项目根目录的 `python -I -B .\backend\coze\native\install_dsh.py D:\ChipFlow-Studio\DSH` 安装。安装器校验 Node 压缩包并生成 `.runtime\dsh.json`。
2. 通过已有的 [构建脚本](build.sh) 和 [部署脚本](activate.py) 部署支持 DSH 的后端和前端。激活时保留现有 Codex 地址，补充 `--dsh-origin http://<Docker 网关>:19095`，令后端允许该 A2A 端点。按部署流程重建对应容器。
3. 使用已有 Windows 运行环境配置启动 Coze。首次配置时用 `start-runtime.ps1 -StudioUser <用户 ID> -Space <空间 ID> -EdaCLI <客户端路径> -Remember` 登记本机权限。
4. 在 WSL 中进入固定版 Coze 源码的 `backend` 目录，使用项目的 Go 1.24 工具链运行 `go run -mod=readonly "/项目挂载路径/backend/coze/native/register_dsh.go"`。脚本在已登记的空间内复用相同端点，检查服务能力，不输出密钥。
5. 在 Windows 的 `backend\coze\native` 下运行 `python -B -m unittest test_dsh`。在 WSL 中进入对应目录运行 `python3 -B smoke_dsh.py`。后者通过真实 Windows CLI 和本地模拟模型检查四个 Profile、并发隔离、任务取消、目录清理和票据重放，无需发起真实模型调用。
6. 可选的本机集成测试使用项目专属 DSH 和本地模拟模型。在 Windows 设置 `$env:CHIPFLOW_DSH_TEST='1'`，执行 `python -B -m unittest test_dsh_mcp`，验证 MCP 工具白名单、额外授权目录和超出权限时的自动拒绝。
