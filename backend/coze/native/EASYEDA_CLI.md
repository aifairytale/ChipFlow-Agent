# EasyEDA CLI · Coze Studio 插件 986

大模型节点的「技能」和「工具」分别保存选择。需要 EasyEDA CLI 时，在「工具 → 探索 → EasyEDA CLI」勾选所需操作。例如检查安装和连接可选 `cli_detect` 与 `cli_doctor`。需要参考官方操作指南时，再在「技能」选择 `easyeda-cli`。

| 节点配置 | 实际可用能力 |
| --- | --- |
| 只选 Skill | 技能检索、阅读与原有授权的脚本入口。不会增加任何 `cli_*` 工具 |
| 只选 Plugin | 可调用手动选择且本机允许的操作，无需上传技能 |
| 两者都选 | 技能和所选插件工具共同可用，不补齐未选命令 |
| 都不选 | 不加载这两项资源 |

原先依赖自动注入的节点需要在「工具」补选。部署不会代改草稿。工作流也可独立使用插件节点。

## 工具分类与批量选择

在大模型节点的「工具 → 探索工具 → EasyEDA CLI」展开插件，可选择「全部添加」「添加本类」，也可展开分类逐项操作。已选齐后可整类或全部移除。批量添加保留已经配置的单项参数。选择 21 项后，执行时会过滤权限，规范工具与旧版兼容入口混选时以规范工具为准。

大模型节点右侧的「工具」按插件、类别、单个工具三级显示。默认只显示已绑定的插件及工具数。展开 `EasyEDA CLI`，再展开「安装与诊断」即可查看 `cli_detect`。仅显示已选工具所在的类别，类别旁的数字是本节点已绑定的数量。不同类别可以同时展开。本次查看中收起再展开同一插件时保留已打开的类别。第三级保留原生工具卡片的参数、复制和设置操作。

在可编辑节点上，三个层级右侧都常显垃圾桶图标。悬停可查看移除范围，批量操作还会显示工具数量。点击即生效，插件和类别收起时也可操作。

| 所在行 | 图标提示 | 对当前节点的影响 |
| --- | --- | --- |
| EasyEDA CLI | 全部移除 | 解除该插件的所有已选工具绑定 |
| 安装与诊断 | 移除本类 | 只解除该插件在此类别下的已选工具绑定 |
| `cli_detect` | 移除 | 只解除这一项绑定 |

每次点击只更新一次节点表单。剩余工具的顺序和参数保留，空类别和空插件自动隐藏。移除不会删除插件资源，也不影响其他节点、技能、工作流和知识库的绑定。只读模式隐藏移除按钮，外部 Agent 保留原有操作方式。

插件开发者在 [plugin-groups.json](plugin-groups.json) 中以插件 ID 为键，填写类别名与对应操作名数组。类别顺序沿用配置顺序，未分组的操作显示在「其他工具」。没有分类配置的插件在添加窗口保留原生界面，在已绑定列表统一归入各自的「其他工具」。更新配置后用 `check_web.py` 验证并重新发布 Web。分类不会改变执行权限。

## 独立绑定验收

[模型调用回执](acceptance/cli-independent.json) 使用 Coze 原生 `FCParam.pluginFCParam.pluginList` 显式选择 18 个规范工具，并通过 `SkillIDs` 单独加载官方技能。真实模型搭配模拟执行器，首轮 53/54，其中直接诊断被合并到安装检测。补充分开调用的说明后，最终首选和关键参数 54/54，前置检测 39/54，同名同参重复 0 次。检测次数单列。节点只选择部分命令时不保证每次都有安装检测。真实环境仍按本机策略限制工具，管理操作未实机执行。[历史版本验收](acceptance/README.md) 保留此前自动绑定版本的数据。

## 两类节点的本机执行路径

- 大模型节点按所选技能构建目录，提供 `skill_read`、`skill_files` 和 `skill_run`。模型按需读正文。获准的本机脚本由 Go 经 `.skills.sock` 交给 WSL，再启动 Windows 运行器。未获本机授权的隔离脚本在 Docker 中执行。仅选技能时，原有策略可能允许检测脚本或少量只读 CLI 命令。选择 CLI 插件后，CLI 操作优先使用所选工具，不能通过脚本补齐未选命令。
- 大模型节点通过 Coze 的插件列表和调用服务执行手动选择的工具。插件 986 的适配器复用同一个私有套接字，本机端按用户、空间、任务核验。插件本身不依赖技能。
- 本机外部 Agent 通过 A2A 领取任务和技能包。Codex 完全访问模式使用 Windows 终端，受限模式可使用任务专属 `chipflow_eda.run_eda`。DSH 使用自身的授权和本地工具。当前 18 个规范 CLI 操作不转发给外部 Agent。

## 先试三个请求

| 在大模型节点的用户提示词中输入 | 预期操作 |
| --- | --- |
| 检查电脑装了哪个版本的嘉立创 EDA 专业版，顺便检查编辑器是否已连接。 | `cli_detect({"doctor":true})` |
| 查 Source API 里 SCH_SourcePrimitiveWire 的 add 签名。 | 探测后使用 `cli_doc_api({"class_name":"SCH_SourcePrimitiveWire","method_name":"add"})` |
| 查看本机 `easyeda-pro invoke --help`。 | 探测后使用 `cli_help({"command":"invoke"})` |

「资源库 → easyeda-cli → 运行环境」显示当前执行器发布的工具和审核状态。「检测环境」只检查依赖。CLI 安装检测以 `cli_detect` 的实际回执为准。`ok`、`value.cliCapable` 和 `value.doctor.connected` 分别回答安装、CLI 能力和连接三个问题。`no_probe=true` 返回的未知值应保留为 `null`。直接诊断使用 `cli_doctor`，检查 `value.connected` 和 `value.versionMatch`。

## 工具和授权

模型标识保留 `chipflow_eda`。命令以 `easyeda-pro` 与 `lceda-pro` 两个发行版的本机帮助为准。把选项中的连字符转为下划线。参数后的星号表示必填。表内 ID 省略共同前缀 `986`。

| 后四位 | 模型工具 | 原始入口 | 参数 | 权限 |
| --- | --- | --- | --- | --- |
| 0004 | `cli_detect` | `scripts/detect-easyeda-cli.ps1` | doctor, no_probe, timeout, text | read |
| 0005 | `cli_help` | `[command] --help` | command | read |
| 0006 | `cli_search` | `--search` | query* | read |
| 0007 | `cli_doctor` | `doctor` | 无 | read |
| 0008 | `cli_open` | `open` | path, headless | session |
| 0009 | `cli_activate` | `activate` | new_window | admin |
| 0010 | `cli_stop` | `stop` | 无 | admin |
| 0011 | `cli_session_list` | `session list` | 无 | session |
| 0012 | `cli_session_close` | `session close` | session*, destroy | session |
| 0013 | `cli_session_abort` | `session abort` | session* | admin |
| 0014 | `cli_mode_query` | `mode query` | 无 | read |
| 0015 | `cli_mode_switch` | `mode switch` | target* | admin |
| 0016 | `cli_invoke` | `invoke` | session*, code / code_file / fn 互斥, args, ext_uuid, timeout | invoke |
| 0017 | `cli_functions` | `functions` | session* | session |
| 0018 | `cli_doc_api` | `doc api` | search, class_name, method_name | read |
| 0019 | `cli_doc_external` | `doc external` | session*, class_name, method_name | session |
| 0020 | `cli_doc_format` | `doc format` | search, class_name | read |
| 0021 | `cli_format_validate` | `format validate` | file*, lenient, no_schema, max_problems | read |

- 只读组含 8 项。会话组含 5 项。加上预审脚本的 `invoke`，一般环境共 14 项。CLI 未配置时，执行器仅提供获得授权的安装检测器。技能的 Windows 脚本授权另行要求本机策略中的原包或重打包 SHA-256、技能名、本机运行开关及检测脚本授权全部匹配。
- `cli_search` 仅找命令。查 API、设计数据格式分别使用 `cli_doc_api`、`cli_doc_format`。先用关键词定位，再用类名和方法名查询详情。`method_name` 必须与 `class_name` 一起传。`search` 和精确查询互斥。空查询只返回条目总数、最多 12 个名称和下一步建议。文档返回 `truncated` 时收窄范围。查询元器件需另行提供对应能力。遇到明确的器件或料号检索时，模型工具列表会排除命令搜索。明确请求查命令名或 `--search` 时保留该工具。
- 管理组平时对模型隐藏。全局停止、激活、切换模式及强制中止必须来自用户的明确要求，且每次经本机审核。`mode switch` 仅允许 `offline` 和 `half_offline` 之间切换。`online` 和未知状态都禁止切换。强制中止可能丢失修改。
- 旧工具 `9860001 eda_status`、`9860002 eda_docs(scope, keyword)`、`9860003 eda_validate(source)` 保留原输入和返回结构。只选旧工具时沿用旧入口。混选时规范工具优先。未升级执行器沿用原有受限技能路径。被拒绝的 CLI 操作不能改走 `skill_run`。
- 本机 Codex / DSH 外部 Agent 沿用各自的本机运行权限。不会把新增的 18 个工具直接转发给 A2A。插件 986 不登记 EPRJ3 工程脚本、`--mcp` 服务启动参数或额外的 Source API 顶层命令。

## 文件、会话和脚本

插件节点输出 `ok`、`operation`、`request_id`、`execution_state`、`result` 和按需存在的 `sessionId`、`artifacts`。`result` 是完整回执的 JSON 字符串。模型手动绑定同样使用 Coze 插件返回结构。业务字段需解析其中的 `value`。`format validate` 应检查 `valid` 及 `value.ok/summary/problems`。`invoke` 外层成功只表示执行了函数，仍要核验脚本约定的业务返回值。`value.ok=false` 会标记 `business_ok=false`。文档和错误信息会移除宿主机路径与日志。

### 让 Agent 生成一份 JS 文件

在同时绑定官方 Skill 和下列插件工具的大模型节点中可使用下面的调用链。这里假定 `easyeda-cli` 是所选技能列表的第一个。手工插件节点之间可直接将上游 `sessionId` 映射到下游 `session`。示例里的尖括号应替换为真实的上游输出。

```text
cli_detect({"doctor":true})
cli_open({"path":"<本次工作流上游工程 ZIP 的 artifact_id>","headless":true})
skill_files({"skill":1,"save_as":"read.js","content":"return await eda.dmt_Pcb.getAllPcbsInfo();"})
cli_invoke({"session":"<cli_open.sessionId>","code_file":"<skill_files.artifact_id>","timeout":60000})
cli_session_close({"session":"<cli_open.sessionId>","destroy":true})
```

1. 工程的 `path`、校验的 `file`、脚本的 `code_file` 都收本次工作流的 `artifact_id`。可用上游 `skill_run` 收集的 `files[].artifact_id`。`skill_files` 的 `save_as` 和 `content` 可暂存 512 KiB 以内的 UTF-8 文件，扩展名为 `.js`、`.esch2`、`.epcb2`、`.epan2` 或 `.txt`。仅保存产物，不会修改技能包或启动解释器。文件名使用字母、数字、下划线、点和短横线。
2. Go 核对加密记录中的用户、空间、执行 ID、文件名及摘要。Worker 再核对大小、类型与 SHA-256。跨任务引用、任意主机路径或 URL 均会被拒绝。单份产物上限 8 MiB。工程目录使用 ZIP，解压总量最多 32 MiB，最多 4096 个条目，只能包含一个 `.eprj3` 工程索引。拒绝越界路径和链接。
3. `cli_open` 省略 `path` 会打开空编辑器。默认 `headless=true`，必要时由本机客户端在托盘启动。可见窗口需审核。双向同步只作用于 Windows 的独立工程副本。`session list` 只返回本任务拥有的会话。操作前核对 origin、renderId 和工程路径。不得接管用户窗口。
4. 默认允许精确匹配的 `return await eda.dmt_Pcb.getAllPcbsInfo();` 和 `return await eda.dmt_Schematic.getAllSchematicsInfo();`。可传 `code` 或 `code_file`，使用默认扩展 `eda`，无额外业务参数。调用已注册函数时可指定 `fn`。未传 `code`、`code_file` 和 `fn` 时按本机 CLI 默认值 `fn=run` 处理，仍需审核。自定义脚本、非空参数或扩展函数调用均需在工程副本上逐次审核。`args` 为 JSON 对象，脚本中通过 `__CLI__.args` 读取。编辑器 JS 在客户端命令环境中执行。
5. `cli_detect.timeout` 单位秒，默认 20，允许 1–300。`cli_invoke.timeout` 单位毫秒，默认 60000。本机预算上限 600000，低于原生命令的 86400000。执行写入的脚本须自行等待对应 Source API 的持久化或派生结果，再返回可核验的摘要。适配器检查副本落盘稳定性并回传工程 ZIP，收到 Studio 落库回执后才允许移除副本。返回的 `artifacts` 和 `download` 用于继续处理和下载。
6. 正常完成、报错或取消后提交自有会话清理。工作流挂起时保留会话。推荐显式 `destroy=true`。`destroy=false` 留下的可见窗口、身份变化、超时、未确认执行以及待落库副本由本机管理员核查。没有通用的自动重放或强制销毁。

## 执行链和授权配置

```text
Coze 大模型或插件节点
  → Studio 可信根工作流上下文
  → externalagents.CLIScope
  → 私有 Unix socket .skills.sock
  → WSL worker.py / cli_jobs.py
  → Windows windows_runtime.py / cli_windows.py
  → 受信 PowerShell 检测器或已指定的 lceda-pro.exe / easyeda-pro.exe
```

同一份 [清单](runtime/cli_tools.json) 生成 [OpenAPI](eda_api.yaml)、[插件元数据](eda_meta.yaml) 和 [Go 嵌入清单](eda_manifest.json)。WSL 与 Windows 也从这份清单读取允许的操作。Studio 在每次模型请求时按当前用户过滤并使用真实工具名。工作流和会话归属不接受模型指定。离线技能容器保持 `--network=none`，无需新增 WebSocket 服务和入站端口。

WSL 的授权文件位于 `/opt/ai-local/coze-studio-0.5.1/chipflow/eda-cli/access.json`。目录权限 `0700`，文件权限 `0600`，仅由本机管理员维护。首次发布应先用只读配置。下表每行都是完整文件内容，选一行使用。保存后在无在途任务时重启 Skills 执行器，刷新已发布的工具列表。服务在派发和执行前还会复查权限。

| 用途 | JSON |
| --- | --- |
| 仅探测和查询 | `{"enabled":true,"levels":["read"],"interactive_review":false}` |
| 推荐配置，文件不存在时的默认值 | `{"enabled":true,"levels":["read","session","invoke"],"interactive_review":false}` |
| 开放自定义脚本逐次审核 | `{"enabled":true,"levels":["read","session","invoke"],"interactive_review":true}` |
| 增加管理类逐次审核 | `{"enabled":true,"levels":["read","session","invoke","admin"],"interactive_review":true}` |
| 暂停新增工具 | `{"enabled":false,"levels":[],"interactive_review":false}` |

### 本机审核与超时排查

在 WSL 的仓库根运行。`--status` 列出在途、未知和待落库请求。审核列表只显示待决编号。详情含脚本正文、参数、任务归属与版本，避免粘贴到外部日志。

```bash
review=backend/coze/native/runtime/cli_review.py
python3 -B "$review" --status
python3 -B "$review"
python3 -B "$review" "$request_id"
python3 -B "$review" "$request_id" --status
```

确认用户明确授权、目标会话与工程版本一致、脚本内容和参数均已核验后，在 120 秒内运行 `python3 -B "$review" "$request_id" --approve "$digest"`。拒绝时用 `--deny`。模型没有批准接口。执行前会再次校验内容与副本摘要。审批被撤销或版本变更时应重新提交审核。相同任务中重复提交的待审操作只取原回执。

WSL 私有目录保存 `<request_id>.json` 及审核时间、摘要和任务状态。Studio 接收请求号后轮询，短暂连接中断只重取同一请求号。工作流自身的截止时间仍然有效。`execution_state=unknown` 或 `error.cause.executionState` 指示仍在运行时，禁止重放，先核实编辑器真实状态。未确认的工程副本在 Windows 仓库 `.runtime/cli-986/` 中保留，待核查后另存并人工恢复。自动清理不删除未确认的工程。已结束任务的普通回执在执行器重启时按七天清理，技能产物沿用每个技能最近 30 条记录的保留策略。

## 测试与发布

先按 [部署说明](../../INSTALL.md) 准备经过校验的 Coze 0.5.1 源码、Go 1.24、已授权本机环境和 Docker 隔离镜像。`build.sh` 对清单漂移、ID 冲突、真实内置目录加载、手动子集、旧工具、独立绑定和跨任务隔离执行检查。修改清单后运行 `python3 -B backend/coze/native/generate_cli.py` 再核对生成文件。

```bash
# WSL，仓库根目录。后面的 CODE 指向 build.sh 已打补丁的源码根。
N="$PWD/backend/coze/native"
python3 -B "$N/generate_cli.py" --check
(cd "$N/runtime" && CHIPFLOW_DOCKER_TEST=1 python3 -B -m unittest test_cli test_runtime test_native test_codex_eda)
(cd "$CODE/backend" && CGO_ENABLED=0 CHIPFLOW_CLI_SMOKE_DIR="$WORKER/agents" go test -count=1 -p 1 -mod=readonly -vet=off ./domain/workflow/internal/nodes/llm -run '^TestCLIWindowsPlugin$' -v)
python3 -B "$N/runtime/smoke_cli.py" "$WORKER/agents" "$DISPOSABLE_PROJECT"
```

`WORKER` 是独立测试执行器的 WSL 根。`DISPOSABLE_PROJECT` 是只用于测试的含空格工程目录，可用官方 `easyeda-eprj3-skill/scripts/init.js --dir` 创建。不提供已有用户工程。`smoke_cli.py --readonly` 不打开会话。Windows 回归在 `backend/coze/native/runtime` 下执行 `python -B -m unittest test_native test_codex_eda test_cli`。

完整模型验收需要本机运行中的 `coze-server` 和已启用的模型，会消耗模型额度。测试使用真实 Studio 大模型节点、原版 Skill 和合成的工作流上下文，替换执行器和存储，管理及写入不会到达客户端。可选环境变量 `CHIPFLOW_CLI_CASES=1,10,37` 只跑指定样例。完整套件基于 [54 条固定用例](cli_cases.json)，达标要求 52 条且关键混淆用例全对。

```bash
bash "$N/test_cli_live.sh" "$CODE" "$MODEL_ID" "$REPORT" "$OFFICIAL_CLI_ZIP"
```

发布前在 WSL 私有目录备份 `workflow_draft`、Compose override，记录旧二进制与本机执行器位置。先验证只读权限，再开放临时会话和固定脚本。回退时暂停新工具，查看在途状态，待会话与副本核查完成后恢复旧 release、对应执行器代码与授权文件。无需迁移数据库。保留新产物和用户后续编辑，草稿备份只在确有恢复需求时使用。
