# Studio Skills 与 Windows 本机运行

在工作流节点的「技能」里绑定资源库中的技能即可。大模型节点沿用现有的工具调用循环。本机 Codex 由 A2A 服务加载同一份平台技能。如需大模型调用 EasyEDA CLI 或 [EPRJ3](../EPRJ3.md) 插件，在「工具」中另行勾选。

本机外部 Agent 也可选择 [Coze 专属 DSH](../DSH.md)。需要访问客户端时选择「标准」或在「自定义」中选择「工作区读写」并开启「技能加载」和「本机运行」，并绑定已授权技能。

## 使用 EasyEDA CLI 工具

大模型节点通过「工具」手动绑定插件，可另选官方 `easyeda-cli` 技能。资源库的「运行环境」只显示本机授权范围。先用 `cli_detect` 探测安装，或传 `doctor=true` 同时检查连接。工作流插件节点可单独选择工具。选择了手动子集时，大模型仅使用该子集内有权限的命令。

脚本执行使用 `cli_invoke`。生成的编辑器 JS 可以先用大模型节点的 `skill_files` 保存为本次工作流的产物，再传 `code_file`。默认仅开放固定只读脚本。会话归属、审批、文件限制和超时恢复参见 [EasyEDA CLI 使用与发布](../EASYEDA_CLI.md)。下方 `easyeda-eprj3` 和本机 Codex 示例仍沿用各自既有的路径。

## 先做一次连接检查

1. 启动 Windows 上的嘉立创 EDA 专业版和本机 Coze，打开「资源库 → easyeda-eprj3」。
2. 在「运行环境」点「检测环境」。看到 Windows 本机、Node.js、Python、已配置 EDA CLI，说明服务和路径可用。此时还没有验证客户端连接。
3. 在大模型或外部 Agent 节点绑定 `easyeda-eprj3`。若选择 DSH，请先在齿轮中选「标准」或在「自定义」中选择「工作区读写」并开启「技能加载」和「本机运行」。在用户提示词中写「请使用绑定的 easyeda-eprj3，运行 lceda-pro doctor，返回实际的连接状态和客户端版本。不要更改工程。」技能按需加载，单纯绑定不会触发脚本。
4. 试运行该节点，检查 `value.connected` 与 `value.versionMatch`。两个字段均为 true 表示已连接且版本匹配。

## 本机 Codex 完全访问模式

可用 `& .\backend\coze\native\start-runtime.ps1 -CodexSandbox danger-full-access -Remember` 让已登记账号与空间中绑定本机技能的 Codex 任务直接使用 Windows 终端。此配置在新任务启动时读取。恢复受限模式时将参数改为 `workspace-write`。未绑定本机技能的任务仍为只读。

完全访问模式不会注册 chipflow_eda MCP。终端直接使用 LCEDA_PRO_CLI、CHIPFLOW_NODE 和 NODE_PATH。技能包仍需通过授权检查，但终端命令不受执行器入口清单、客户端排队锁和产物收集规则约束。任务可访问当前 Windows 账号有权访问的文件、程序及网络。只允许可信的工作流、输入和技能。下文的 MCP 说明适用于默认受限模式。

## 实际运行路径

| 发起方 | 调用方式 | 产物 |
| --- | --- | --- |
| 大模型节点、技能页试跑 | Go 后端校验用户、空间、技能包和入口，经共享目录的 `.skills.sock` 请求 WSL 的 `worker.py`。Windows Python 启动被批准的 Node.js、Python、PowerShell 脚本或 EDA CLI | Studio「运行记录」和文件存储。可用同一技能的历史文件 ID 继续处理 |
| 本机 Codex 外部 Agent | A2A 发送一次性任务标识。服务领取本次选择的技能，在临时目录生成索引和工作副本。Codex 用任务专属的 `chipflow_eda.run_eda` 直接启动 Windows 入口，走本地标准输入输出，无需 Coze `skill_run` | 仓库的 `.runtime/codex-outputs/<任务 ID>/`。通过最终回答传递路径，任务临时目录会回收 |
| 本机 DSH 外部 Agent | 独立的 Windows DSH 进程加载已选技能。开启本机运行且已绑定授权技能后，通过任务专属的 stdio 工具调用已授权入口。运行技能脚本还需启用脚本执行 | DSH 安装目录下的 `outputs/<任务 ID>/` |
| 其他 A2A 服务 | 按节点授权访问 Coze 提供的工具、技能说明或离线执行。不能请求 Windows 本机执行 | 受 Coze 工具及远端服务能力限制 |

本机 Codex 仍使用临时会话。无本机授权时使用只读模式。绑定已授权的本机包时，终端可以写入任务工作区及产物目录。Windows 的终端沙箱与桌面账号对客户端通信的访问权限不同，所以需要调用编辑器时使用本次任务的 stdio 工具。仅这个工具预先获准执行指定入口。它使用原始 ZIP，工作副本中的代码修改不会进入该进程。未启用全局终端命令授权，未增加网络监听端口。参见 [Codex Windows 沙箱](https://learn.chatgpt.com/docs/windows/windows-sandbox) 和 [MCP 配置](https://developers.openai.com/codex/mcp/)。

同一账号的不同节点可并行推理，每次脚本执行重新准备输入和临时目录。两条路径共用 Windows 客户端锁，访问同一桌面客户端的脚本排队执行。会话历史只包含工作流可见的文本与变量，不共享进程、工作目录或隐式文件。Coze 的外部 Agent 工具轮次限制只统计发回 Coze 的工具请求。本地执行还受任务超时和外部模型服务的限制。

## 安装和启动

适用于 Windows、WSL2 Ubuntu 22.04、WSL 中的 Docker Engine 以及 [Coze Studio 0.5.1 部署](../../../INSTALL.md)。先安装 Windows Node.js、Python、PowerShell 7 和 EDA 客户端。任务需要 Codex 时，使用当前 Windows 账号登录 Codex Desktop。启动脚本面向默认 WSL 发行版及 `/opt/ai-local/coze-studio-0.5.1/chipflow`，要求 Coze 已启用本机 A2A 来源。

在仓库根目录执行。已导入的技能使用原资源，不需要重复上传。新部署可通过以下命令从固定提交生成四个可导入的 ZIP。输出在 `.runtime/easyeda-packages`，打包时校验完整 SHA-256，不执行技能代码。

```powershell
& .\backend\fetch-upstream.ps1
python -B .\backend\coze\native\runtime\package_easyeda.py
```

在 WSL 中从仓库根目录准备 Windows 依赖。只使用本机执行时可跳过离线容器镜像。

```bash
cd backend/coze/native/runtime
python3 -B build_runtime.py --windows-deps "$HOME/.cache/chipflow-skills"
# 需要离线执行时再构建容器
python3 -B build_runtime.py "$HOME/.cache/chipflow-skills"
```

第一次在 Windows PowerShell 中设置授权账号、空间和可执行文件。StudioUser 是 Studio 数字用户 ID，Space 是网址中的空间 ID。可显式指定 `-Python`、`-Node`、`-Pwsh`、`-Policy`。

```powershell
$runtime = '.\backend\coze\native\start-runtime.ps1'
& $runtime -StudioUser $StudioUserId -Space $SpaceId -EdaCLI 'D:\Program Files\lceda-pro\lceda-pro.exe' -Remember
& $runtime -StatusOnly
```

- `-Remember` 在仓库的 `.runtime/windows-runtime.json` 保存 ID 和本机路径，不保存密码、登录令牌和模型密钥。以后使用仓库根目录的 `coze-start.cmd` 会同时启动 Studio、Skills 和 Codex A2A。重复调用复用同一套进程。直接用 Docker Compose 启动容器时需另运行 `& $runtime`。
- 只停止本机服务可用 `& $runtime -Stop`。需要替换策略或升级程序时，先等待任务结束，再停启服务。停止整套 Studio 用 `coze-stop.cmd`。启动器不会安装 Windows 常驻服务或计划任务。
- 默认使用 `.skills.sock`、`.desktop.json` 和 `.codex-local.json`。它们位于 WSL 的私有 agents 目录。Coze 容器无需挂载 Docker 控制套接字。不要将该目录和 Windows 运行器目录开放给其他用户。日志在 `.runtime/skills-*.log` 和 `.runtime/codex-a2a-*.log`。本机 Codex 工具审计只记任务、技能、入口和退出码。
- 仅需隔离运行时可以单独使用 `runtime/start-skills.ps1`，不传本机授权参数。没有已保存的本机配置时，Coze 启动脚本不会自动授权本机执行。

## 新技能和权限

1. 在「资源库 → ＋资源 → Skills」选择自定义或本地文件。导入 SKILL.md、ZIP 或 .skill。压缩包的根目录或一级子目录包含一份 SKILL.md。正文上限 64 KB，压缩包上限 8 MB，展开后最多 32 MB、4,096 项。请排除 .git、.venv、node_modules、.ssh 和 .env。禁止链接、重名文件和加密 ZIP。
2. 「编辑技能」可改说明、图标和列表短描述。绿色对勾代表技能已保存、可读取。列表短描述留空时，已知 EasyEDA 技能使用中文短句，其他技能取首句并按显示长度截短。完整描述保留。项目侧栏的关联只用于整理，节点要在「技能」中选择，每个节点最多 12 个。
3. 一般技能可只读或选择「允许隔离运行包内脚本」。离线容器支持 .js、.mjs、.cjs 和 .py，默认无外部网络，非 root、只读根目录和临时工作区。限 1 CPU、384 MB、64 个进程、30 秒。没有桌面客户端权限。
4. 需要 Windows 权限时，由部署者审查整个 ZIP、入口和参数，执行 `Get-FileHash -Algorithm SHA256 <包路径>`。以 [本机策略](easyeda-policy.json) 为例，在受控的策略副本中添加精确哈希、名称、脚本相对路径列表和是否需要 EDA。可选的 `repacked_sha256` 只匹配另一份已核实的完整 ZIP。用 `-Policy` 指定该文件并重启。之后在资源设置勾选「允许 Windows 本机运行」并保存。未授权或换版时拒绝执行，不按技能名称推断权限。完成导入或替换后请检查授权。
5. Windows 本机脚本继承当前 Windows 账号的文件、客户端和网络访问能力。临时目录、参数校验与精简环境变量不能替代操作系统隔离。只批准可信版本，避免接收脚本代码、动态模块或任意路径。默认策略禁止 `build.js --gen`、重定向 `--cli`、`eda.js run`、任意 shell 及启动 `bridge-server.mjs`。
6. 依赖由部署者维护。导入技能或模型调用不会自动执行 npm、pip 安装或包内初始化脚本。Node 依赖由 `runtime-lock.json` 固定全部版本和 SHA-512。更新后重新运行依赖准备命令。Windows Python 第三方依赖建议装入审核过的专用环境，并通过 `-Python` 选择解释器。需要离线容器的 Python 依赖时更新镜像后重建。只把技能、输入和输出交给受信模型及 Agent。

## 工具与可复制示例

大模型通过 `skill_files`、`skill_read` 和 `skill_run` 使用已绑定包。参数 `skill` 是节点中的序号，从 1 开始。包根是工作目录，输入写入 `inputs/`，默认从 `outputs/` 收集文件或文件夹。目录返回 ZIP。也可以传 `stdin` 和 `outputs` 相对路径。Windows 本机单次上限 600 秒，Coze 输入、产物各 16 项、合计各 8 MB，日志各保留 12 KB。节点本身超时更短时会提前取消。

下列参数可用于第一个绑定的 easyeda-eprj3。手动试跑时，在下拉框选 script，将 args 的数组填入参数列表。

```json
{"skill":1,"script":"lceda-pro","args":["doctor"]}
```

```json
{"skill":1,"script":"scripts/init.js","args":["--dir","outputs/ChipFlow_Demo","--name","ChipFlow_Demo"]}
```

```json
{"skill":1,"script":"scripts/validate.js","args":["--dir","inputs/work/ChipFlow_Demo","--json"],"inputs":[{"name":"work","run":"上次返回的 id","file":"ChipFlow_Demo.zip","unpack":true}]}
```

Studio 的历史产物仅限同一用户、空间和技能，保留最近 30 次。也可从上次试跑点击「解压为输入」。长期使用的文件请另存。Codex 本机调用使用技能目录名和本机产物路径。其 stdio 工具接受 `inputs` 里的文本，或读取任务技能目录 `inputs/` 下同名的普通文件。

**验证系统库调用**。下例在本机使用 STM32 解析器件，仅做规划，不导入客户工程。出现 `Plan: cf-plan` 代表规划成功。它不会生成可投产的 PCB。

```json
{
  "skill": 1,
  "script": "scripts/build.js",
  "args": ["--plan","--design","inputs/device.json","--dir","outputs/test","--schematic-only"],
  "inputs": [{"name":"device.json","text":"{\"name\":\"cf-plan\",\"parts\":[{\"id\":\"U1\",\"ic\":\"STM32F103C8T6\",\"lcsc\":\"C8734\",\"pins\":{},\"autoNC\":true}],\"sch\":{\"place\":{\"U1\":[900,800,0]},\"wires\":[]}}"}]
}
```

| 技能或能力 | 需要什么 |
| --- | --- |
| easyeda-format 的 validate.js 和 validate-source.js | Node.js、Ajv 与已有数据即可 |
| easyeda-api | 可查阅包内类文档，或用 lceda-pro doc api --search 搜索本机 CLI 文档。未启用任意 JS 执行 |
| easyeda-cli | PowerShell 7 可运行 scripts/detect-easyeda-cli.ps1 -Doctor。也可以直接选择 lceda-pro |
| easyeda-eprj3 的 init.js、validate.js、erc.js、drc.js、netlist.js 等 | 本地工程数据充足时可以离线处理 |
| easyeda-eprj3 的 build.js | 使用系统库时连 --plan 也会调用客户端。完整构建还可能涉及导入和编辑器检查 |
| 已授权的 eda.js 子命令 | 可请求 doctor、search、pins、netlist、sch-drc、screenshot、pour、route。依赖客户端版本和工程状态，入口授权不代表所有操作都已实测 |

「工具 → 探索工具 → EasyEDA CLI」中的 eda_status、eda_docs、eda_validate 仍保留，可用于只查询连接、文档和单文件格式。Windows 本机技能无需依赖这三项。这里通过 `skill_run` 直接运行 `lceda-pro` 的旧入口只允许 doctor、帮助、mode query、文档搜索和格式校验。新版 `cli_*` 工具采用单独的权限清单。校验检查内层 `value.ok`，外层调用成功并不保证文件有效。包内校验、编辑器单文件格式检查、工程级 ERC/DRC 和生产复核覆盖范围各不相同。

## 回归验证

```powershell
# Windows，在 backend/coze/native 内
python -B -m unittest discover -s runtime -p 'test_*native.py'
python -B -m unittest discover -s runtime -p 'test_codex_eda.py'
python -B smoke_native.py $SpaceId $ProjectId scripts
```

`smoke_native.py` 的 llm 和 agent 模式会新建临时草稿，真实调用模型，并在结束时删除测试草稿。会消耗对应服务的额度。脚本使用当前登录人的资源，登录可能使浏览器旧会话失效。WSL 的容器回归从 runtime 目录执行 `CHIPFLOW_DOCKER_TEST=1 python3 -B -m unittest test_runtime`。

参考 [官方 build.js](https://github.com/easyeda/easyeda-eprj3-skill/blob/93c2598e19ca433f833a32ad727aaaf3543c37ac/scripts/build.js) 和 [官方 eda.js](https://github.com/easyeda/easyeda-eprj3-skill/blob/93c2598e19ca433f833a32ad727aaaf3543c37ac/scripts/eda.js)。
