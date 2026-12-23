# ChipFlow Studio 本地后端

本阶段交付一个从文字需求到候选工程和评审记录的 Coze 草稿。运行期间由本地工具打开嘉立创 EDA 专业版的独立无界面会话。输入、模型输出、库信息、设计文件和检查结果按任务隔离。不会改写客户打开的工程。

## 已有环境怎么用

在项目内打开 `ChipFlow_Badge_Design`，选择「试运行」，在开始节点填写完整需求 `input`。运行器 `agent` 可留空或填 `codex`，也可以指定 `dsh`。切换运行器无需编辑画布代码。示例见 [徽章](fixtures/badge.txt) 和 [分压板](fixtures/divider.txt)。

使用前在工程根目录运行以下命令。已运行时会显示现有进程。此命令只启动本次 Windows 会话中的桥接进程，不注册开机任务。

```powershell
.\backend\start-bridge.ps1
```

结束使用时执行 `.\backend\start-bridge.ps1 -Stop`。运行中的任务会先完成。关闭桥接进程后，原生 Agent 节点会报告不可用。Windows 或 WSL 重启后，按原本方式启动本地 Coze，再启动桥接进程。

试运行结束后，在 `.runtime/runs/<task_id>/` 中查看文件。保留整个 `easyeda/` 目录，然后在客户端打开其中的 `.eprj3`。索引依赖旁边的 `sch/` 和 `pcb/`。用户在客户端下载后自行修改的版本不会回写本地任务。

| 字段 | 含义 |
|---|---|
| status | 当前版本返回 `needs_human` 或 `failed`。前者需人工评审，后者表示某项执行失败。Coze 运行成功仅说明节点完成调用。 |
| task_id、agent | 一次性本地任务标识和实际选用的运行器。 |
| architecture、interfaces | DeepSeek 的方案和接口建议。 |
| summary、issues | Agent 的判断和本地检查汇总。issues 是 JSON 数组字符串。 |
| evidence | JSON 字符串，含库存时间、料号数量、网表、板层回读和 DRC 状态。 |
| artifacts | JSON 数组字符串。路径相对本仓库根目录。 |

完成命令行试跑后可执行 `python backend/verify_run.py <执行编号> --bundle`，会在 `.runtime/reviews/` 生成已校验的评审 ZIP。压缩包保留完整工程目录、BOM 和检查报告，排除登录信息、原始会话和控制台日志。加上 `--reopen` 后，会先在临时副本核对网表并调用 lceda-pro 回读页名、器件数和铜层，成功后再保存 ZIP。

需要更新物料库存时，可[仅重跑库存节点](INSTALL.md#只复查原-bom-的库存)，无需重复调用 Agent 和 EDA。

## 画布和原生扩展

```mermaid
flowchart LR
    A[开始] --> B[DeepSeek 方案]
    B --> C[Python 国内贴片库存]
    C --> D[ExternalAgent]
    D --> E[Python 核验]
    E --> F[结束]
```

每个节点下方有一条可编辑的 Coze 画布注释。编排代码见 [workflow.py](coze/workflow.py)。保留原始输入并直接传到库存、Agent 和核验节点，避免多轮转述丢失型号。

1. 大模型只输出 `architecture`、`interfaces`、`risks` 三个字符串。缺少任何一项时禁止继续构建。Coze 0.5.1 的 LLM 适配器要求数值参数的 content 写成字符串，`enableChatHistory` 为布尔值。
2. [库存代码](coze/stock.py) 在 Coze Python 代码节点里用 httpx 发起业务 HTTP 请求。先按 C 编号访问[嘉立创国内贴片元器件库](https://www.jlc-smt.com/lcsc/index)核对产品，再按同一编号查询页面使用的动态库存。静态页面上的默认 0、立创商城现货和海外数量均不作为判定依据。同一编号的已核实数量在十分钟内可复用，保留原查询时间。匿名请求失败、站点变更或返回非产品页面时记 unknown。连续两次未返回商品页时停止本轮查询。24 小时内的上次成功证据单独标 previous，超过十分钟不可用于选料。接口由网站维护，部署前需复测。快照不等于预留物料，也未计算小批量损耗。
3. [Go 节点](coze/native/agent.go) 注册在 Coze Studio 后端，类型 `ExternalAgent`，内部 ID 为 905。现有 0.5.1 画布只认识内置表单，故以代码表单保存。Go 在编译图时识别第一行 `# chipflow.external-agent/v1` 并选用原生适配器。旧服务端运行该表单时会明确报错。不要删除标记。运行记录必须出现 ExternalAgent。此版没有新增前端节点菜单。
4. [Windows 桥接进程](bridge.py) 领取任务，调用 [本地 Agent](agent.py)、[器件库解析](eda/resolve.cjs)、[构建脚本](eda/build.py)、[客户端 PCB 复查](eda/pcbcheck.cjs)。复杂任务默认 Codex。DSH 需要事先在本机为 headless profile 配置可用模型。缺少凭据报 MISSING_CREDENTIAL，不借用 Coze 的密钥，不隐式切换供应商。两种 CLI 都接收标准输入，模型文字不能指定可执行文件、环境变量或本机路径。
5. [核验代码](coze/verify.py) 核对任务号、需求哈希、产物路径、现货数量和预检结果。生成草案时仍保留缺料、未布线和 DRC 报告。最终审核由用户进行。

## 支持范围

- 徽章示例由 [规则](eda/rules.py) 和 [参数化电路](eda/badge.py) 识别和构建。它使用实际库件的引脚热点，按用户约束建立两个 16 × 8 子阵列。模型评审两路 I²C 和接口冲突，选择可用管脚组合或返回未决。封装、数字、型号或尺寸改变后，不应假定仍可使用这套电路。
- 对其他小型电路，可提供明确的立创编号。当前最多查询 8 个显式编号，Agent 根据真实器件、引脚和需求提出至多 24 个位号、2 或 4 层的结构化电路，校验后生成源文件。若数量不足、资料有歧义或无可验证电路，仅交付方案与问题清单。此阶段尚未实现通用自动选型。
- 工作流止于设计评审。没有自动布线、内层铺铜、生产资料或制造签核。内层名称表达设计意图，不证明已建立完整电源面。不会订购元件、提交打板或发布工作流。

## 任务与产物

本地采用任务和产物文件协议 v1，借用了 A2A 的任务状态概念，没有实现 A2A 网络协议、发现或远程认证。容器只挂载队列目录，Windows 端持有工程文件和 CLI。每个任务生成新的 32 位十六进制随机名。

| 位置 | 说明 |
|---|---|
| `.runtime/queue/` | Go 原子写入 .task，进程改名 .running 领取，原子写出 .result。Go 读完后删除结果。取消或超时留下 .cancel，执行器在子进程等待期也会检查。 |
| `.runtime/library/` | 真实符号和封装几何短期缓存，有效一小时。按料号集合和解析器内容分隔，命中时仍验证料号。库存使用独立的短期缓存。 |
| `.runtime/runs/<id>/requirements.json` | 原文及 DeepSeek 三项输出。 |
| `stock.json`、`library.json`、`review.json` | 国内库存、嘉立创库原始几何、外部 Agent 决策。 |
| `design.json`、`bom.csv` | 官方构建入口消费的设计源、按角色分组的料号和实际用量。缺货候选仅保留占位封装，BOM 标 blocked。 |
| `easyeda/`、`build-report.json` | EPRJ3 全工程、构建检查报告。未使用跳过 ERC 或 DRC 的参数。 |
| `pcb-check.json`、`netcheck.json` | 客户端同步原理图、保存板层后执行的 PCB DRC，以及独立重跑的网络对照。网络逻辑一致仍可能有未连接的物理焊盘。 |
| `manifest.json` | 任务状态、决定、文件哈希和检查结果。每个任务目录独立，可回看。初版不自动合并候选。 |

外部节点最多等待 1200 秒，执行器串行使用桌面客户端。单次运行需数分钟。超时或崩溃后的目录仅供排查，重新提交需求会生成新目录。本工作流限本地可信人员使用。Coze 的 Local Python 已启用本机代码执行，应隔离不可信用户。模型会收到设计文字与器件信息，按所配置模型提供商处理。不要把凭据、客户原文、运行日志或工程目录提交到 Git。
