# EasyEDA CLI 插件 986 验收记录（历史版本）

以下为此前自动绑定版本的测试记录。当前版本采用[独立绑定](../EASYEDA_CLI.md)，这些分数不代表当前版本。

2026-12-24，ChipFlow Studio 本机部署。开发基线为 `codex/badge-backend` 上的 `2c96e06`，Coze Studio 0.5.1，Go 1.24.13，WSL2 Ubuntu-22.04，Windows 嘉立创 EDA 专业版 `4.1.126.e878aa07`。工具用法、权限、复现命令及回退步骤见 [使用说明](../EASYEDA_CLI.md)。

## 验收结论

| 检查范围 | 实际结果 | 验证边界 |
| --- | --- | --- |
| 工作流工具选择器 | 展开 EasyEDA CLI 后逐名核对 21 项 | 18 个 `cli_*` 加 3 个旧 `eda_*`，未向用户草稿添加节点 |
| 资源库运行环境 | 先显示 8 项只读，随后显示 14 项 | 当前已授权 8 个只读、5 个会话和 1 个预审脚本入口。4 个管理工具默认隐藏，手动选择也受权限检查 |
| [真实模型路由](cli-routing.json) | 最终构建 54/54，达到至少 52 条的门槛 | 真实 Coze 大模型节点和模型请求，使用测试执行器和临时存储。18 个工具在这一组中均可见 |
| [模型到客户端的只读联调](cli-live-readonly.json) | 2/2 | 自动绑定 Skill 后查询导线方法，另测 ESP32 器件检索不会误用命令搜索 |
| [真实 Windows 执行](cli-windows.json) | 14 个授权入口中 13 个取得成功回执 | 在已部署的执行器上完成。`cli_doc_external` 实际返回 `COMMAND_SPACE_NOT_READY`，尚未验证有扩展帮助时的正常返回 |
| 旧工具兼容 | 3 个旧工具均通过真实 Windows 调用 | 用旧版画布结构和原参数重建节点，未运行用户的业务工作流 |
| 工程及草稿保护 | 两个临时会话均关闭，`remaining=0`，测试工程原始归档字节一致 | 发布后按 ID、最后编辑时间、画布 SHA-256 逐行比对 `workflow_draft`，全部一致 |

## 模型如何计分

[54 条提示](../cli_cases.json) 为每个工具各安排一条中文要求、一条官方命令和一条改写。题目没有给出 Coze 操作名。通过 [验收程序](../eda_live_test.go) 加载官方 `easyeda-cli` 包，用 `skill_read` 读取原版 `SKILL.md` 开头和安装检测说明，保留其余文件的按需读取能力。官方包重打包后 SHA-256 为 `254df33992be24edae70164bb9c1e832078476340a54bce5215e4fc8bae14da9`。

使用 Studio 启用的 `deepseek-v4-flash`，本机模型 ID `100003`，温度 0，关闭思考。经 Coze 大模型节点的 `Build` 和 `Invoke` 执行。题设已给出会话 S1 的归属和管理操作授权。脚本、管理及写入类调用只到达测试执行器。模型可用工具根据该测试空间的清单生成。结果描述这次固定条件下的调用表现，模型再次运行可能存在波动。

- 读取技能、浏览文件和前置检测独立处理。首个业务工具、必要参数、执行器收到预期操作和节点完成状态须同时正确。按模型的 `tool_call_id` 合并重复回调，再按同名同参统计重复请求。本轮重复请求为 0。
- 安装检测与编辑器诊断、命令搜索与 API / 格式搜索、`cli_invoke` 与 `skill_run` 均区分正确。没有把 CLI 转到 `skill_run`。
- [首轮发布验收](cli-routing-initial.json) 得分 53/54。第 27 条先查 `cli_session_list`，再调用 `cli_session_close({"session":"S1","destroy":true})`。虽然随后正确关闭，首选仍记作失败。最终构建对相同 54 条请求完整重测，第 27 条直接调用正确的关闭工具，54 条首选及关键参数均通过。
- 50/54 条在业务操作前发出检测，含 3 条检测本身。第 10、12 条直接请求诊断，第 25、30 条直接操作给定会话。此项单列，未计入首选通过率。
- 首轮发布后通过 [复跑脚本](../test_cli_live.sh) 抽查第 1、37 条，安装检测和带 `code_file`、`args`、`timeout` 的脚本调用均通过。两条抽测不计入完整套件得分。

## 模型直达 Windows 的补充验证

在最终构建上用临时 Go 测试覆盖层替换验收程序中的模拟执行器，连接独立的只读 WSL 执行器和真实 Windows 客户端。只绑定官方技能，使用简短的通用系统提示，让节点自行选择工具。使用合成工作流，不注入手工的命令映射示例。两条额外的自然语言请求单独计分。

- 询问 `SCH_SourcePrimitiveWire.add` 签名时，模型调用 `cli_detect`、`cli_doc_api`，准确传入类和方法。执行器回执包含 `params` 与 `returns`，模型回答包含 `SourcePrimitiveWire` 与 `AddOptions`。此处核对工具与参数，不对整段回答做逐字判定。
- 搜索 ESP32 器件料号时，早期实现曾额外调用命令搜索。现按最新用户消息区分器件查找和明确的指令查询，不根据历史或工具内容推断。修正后只做安装检测，没有用 `cli_search`、`skill_run` 或 `cli_invoke` 查料。这个插件没有接入元器件库存或料号数据库。
- [回归测试](../eda_tools_test.go) 同时覆盖中文、英文、多模态文本、上下文变化和 `lceda-pro --search component` 这类明确的命令搜索。`cli-live-readonly.json` 记录实际输入及调用，复查时可将其中的输入发给已绑定官方技能、只开放只读工具的节点。

## 客户端与隔离

[真实客户端测试脚本](../runtime/smoke_cli.py) 通过私有 `.skills.sock` 提交请求。回执只保留必要字段，移除身份、请求号、本机路径、源码、会话标识及工程内容。最后的 `cli_finish` 是内部清理请求，不计入工具数量。

1. `cli_detect(doctor=true)` 确认发行版、版本、CLI 能力和本机授权的可执行文件一致。原检测器未提供 `versionMatch` 时保留空值。独立 `cli_doctor` 返回 `connected=true`、`versionMatch=true`。命令帮助、搜索、模式查询均成功。
2. 分别查找 `SourcePrimitiveWire`、`SCH_SourcePrimitiveWire` 和 `add`，取得方法参数及返回结构。格式查询命中 `EStrokeStyle`。额外检查空查询，API、格式目录分别有 714 和 199 个条目，回到模型的索引各限 12 个名称。
3. 独立完整的最小原理图页通过校验。故意损坏的数据返回 `UNSUPPORTED_FORMAT`。另测初始化模板中的原始图页，当前客户端报告 `REF_DANGLING` 和 `COMPANION_MISSING`。工具保留原生外层 `ok=true`，校验失败时另有 `valid=false` 和 `execution_state=failed`。
4. 创建空白隐藏会话及包含空格的临时工程副本，核对各自的 `sessionId`。`cli_functions` 返回的已知扩展数分别是 0 和 1。两种会话均无可用的扩展帮助，工程读操作后的再次查询同样返回 `COMMAND_SPACE_NOT_READY`。这不影响内置 `eda` API 文档查询。
5. 通过 `code_file` 执行 PCB 枚举，再通过 `code` 执行原理图枚举，各返回 1 条。两者均为预审只读脚本。未对真实工程执行自定义写入，未停止客户端、切换全局模式、激活窗口或强制中止会话。这些路径仅作替身验证。

## 自动化和兼容性

- `generate_cli.py --check` 及构建中的五个 Go 包测试通过。覆盖内置目录 ID 与版本、参数转换、嵌套 `args`、手工子集去重、技能身份、权限变化、文件归属和轮询断线后不重发。旧入口保留 `9860001` 到 `9860003`。
- [TestCLIWindowsPlugin](../eda_catalog_test.go) 使用 `v1.0.0` 的插件节点配置，经 Coze 的 `Adapt / Build / Invoke` 流程先连接独立测试执行器，再连接最终发布的本机执行器。两次均调用实际 Windows CLI。覆盖旧状态、文档、校验及新版检测、API 搜索和手动绑定诊断。旧 `eda_validate` 收到故意构造的无效源码并按约定返回 `ok=false`。插件目录取自实际构建，工作流元数据查询使用测试实现。
- WSL 启用隔离 Docker 测试后，`test_runtime test_cli test_native test_codex_eda` 共 42 条，38 条通过，4 条仅适用于 Windows。编译高负载时有 3 条沙箱用例超时，停止并发编译后保持原限时复跑通过。另在 WSL 独立执行 `test_cli`，19 条全部通过。
- Windows 的 `test_cli test_native test_codex_eda` 共 30 条，24 条通过，6 条仅适用于 WSL。DSH 与 MCP 相关用例共 14 条，11 条通过，3 条需显式启用外部服务的用例跳过。Web 发布检查 10/10，通过脚本语法检查。
- [替身测试](../runtime/test_cli.py) 涵盖安装缺失、断连、撤权、跨用户或跨任务操作、用户窗口、路径越界、错误参数、审核绑定的工程版本、超时禁止重放、执行器重启、工程落库确认和业务失败。真实客户端测试与替身验证分开记录。

## 本机发布

运行目录为 WSL 的 `/opt/ai-local/coze-studio-0.5.1/chipflow/`。本次不需要数据库迁移。第一次激活遇到 Milvus 已离线，部署自动回退。恢复依赖后重新激活，确认 Milvus 健康、Coze 后端监听、Web 返回 HTTP 200，Skills 执行器已更新，原有 Codex 和 DSH 服务继续运行。最终发布前再次备份并比对 34 条草稿记录。

| 发布项 | 相对运行目录的位置 |
| --- | --- |
| 生效的后端二进制 | `releases/opencoze-187a8b016c3e` |
| 首轮发布后保存的 Compose 配置 | `releases/override-20261224-192829.yml` |
| 首轮发布的后端二进制 | `releases/opencoze-36b8c225a4df` |
| 修正器件检索前的配置和草稿 | `cli-MB9DqrfJ/before-routing-bt6GCzxS/` |
| 发布前的后端二进制 | `releases/opencoze-da473795084b` |
| 发布前的 Compose 配置 | `releases/override-20261224-190859.yml` |
| 草稿、配置和校验备份 | `cli-MB9DqrfJ/pre-cli-kPd4kbIR/` |
| 当前本机策略 | `eda-cli/access.json`，`read + session + invoke`，`interactive_review=false` |

已核对挂载二进制 SHA-256 为 `187a8b016c3ef326bd43650a467784c87ec0d3869e38bb8e105e4889c2bdf3da`。备份和原始日志留在本机私有目录。回退时应先核实在途请求和未落库副本，恢复对应版本的后端及执行器，保留用户发布后的工作流修改。
