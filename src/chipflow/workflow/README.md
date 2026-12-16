<div align="center">

# 芯流 ChipFlow · DCDC 工作流节点

**`src/chipflow/workflow`（Python 包 `chipflow.workflow`）**

一句需求 + 一个 LCSC 编号 → 数据手册 PDF → 结构化事实 → 电路级 `design.json` → `.eprj3` 原理图 + 截图

`LangGraph` · `DSH Agent` · `PyMuPDF` · `easyeda-eprj3-skill`

</div>

---

## 目录

- [1. 它是什么](#1-它是什么)
- [2. 节点流水线](#2-节点流水线)
- [3. 模块地图](#3-模块地图)
- [4. 运行前提](#4-运行前提)
- [5. 快速开始](#5-快速开始)
- [6. 产物布局](#6-产物布局)
- [7. 节点 1：需求获取 + 数据手册下载](#7-节点-1需求获取--数据手册下载)
- [8. 节点 2：数据手册结构化抽取](#8-节点-2数据手册结构化抽取)
- [9. 节点 3：recipe 选型 + 参数化](#9-节点-3recipe-选型--参数化)
- [10. 节点 5：build.js 构建门禁](#10-节点-5buildjs-构建门禁)
- [11. 节点 6：截图 + 人审核](#11-节点-6截图--人审核)
- [12. 状态与错误语义](#12-状态与错误语义)
- [13. 测试](#13-测试)
- [14. 设计文档与后续](#14-设计文档与后续)

---

## 1. 它是什么

本目录是 ChipFlow 的 **DCDC 电源链路**实现（仓库标准路径 `src/chipflow/workflow/`）：把一句自然语言需求和一个 LCSC 器件编号，加工成下游可以继续使用的结构化设计输入。

当前已落地六个节点：

| 节点 | 一句话职责 | 是否需要模型 | 核心产物 |
| --- | --- | --- | --- |
| 节点 1 | 需求留档 + 下载芯片数据手册 PDF | 否（纯脚本） | `datasheet.pdf`、`meta.json` |
| 节点 2 | 把 PDF 抽取成结构化数据手册结论 | 是（DSH Agent，profile `node2`） | `datasheet.json`、`extraction_report.json` |
| 节点 3 | 选 recipe、落参数、生成电路级设计 | 是（DSH Agent，profile `node3`） | `recipe_plan.json`、`design.json`、`recipe_report.json` |
| 节点 4 | 单次 agent 绘原理图几何（geometry_base → 开卷/联网/读图 → design.json）；节点 5 构建后看截图做唯一一次视觉自检并局部修补（不重画）；绘图可选 DSH（默认）或 Codex Agent（`--agent codex`） | 是（DSH Agent，profile `node4` / `node4-vision`；可选本地 Codex `gpt-6.3-astra` / `medium`） | `design.json`（含 sch）、`geometry_report.json`、`codex_turn.json`（Codex 模式）、`repair_report.json` |
| 节点 5 | 把节点 4 的几何交给 `build.js` 落盘、跑门禁并截图返回节点 4 | 否（纯脚本） | `.eprj3`、截图、`build_attempt_<n>.json` |
| 节点 6 | 对 `.eprj3` 截图，人审核，Agent 判断回退 | 截图 / 人审 + Agent（profile `node6`） | 截图、`review_report.json` |

**设计约束**（与根 README 的「古法编程」一致）：

- **脚本优先**：下载、PDF 拆页、schema 校验、recipe 合并、几何结构校验都由确定性代码完成，模型只在节点内部做它擅长的判断。
- **产物落盘**：节点之间只通过磁盘上的 JSON 交换状态，不靠模型记忆。
- **不猜、不补**：手册没写的内容写 `missing[]`；冲突写 `conflicts[]`；解决不了就**硬停「举手」**，不带着错误进入下一节点。
- **边界明确**：本目录不写 `sch` / `pcb` / `board` 几何，不做 OCR，不选备选料（节点 4 负责），不替用户修改需求。

> 当前形态是**六个独立的 LangGraph 子图**，通过 `langgraph.json` 分别注册为
> `node1` / `node2` / `node3` / `node4` / `node5` / `node6`，由命令行按顺序串起来；
> 节点 4 先单次绘图写 `design.json`，节点 5 构建并截图后把截图与不合格项返回节点 4
> 做唯一一次视觉自检与局部修补。一条或多条链路合成一张总状态机的工作仍在路线图上。

---

## 2. 节点流水线

```mermaid
flowchart LR
    R["一句需求<br/>+ LCSC 编号"] --> N1["节点 1<br/>需求获取 + PDF 下载"]
    N1 -->|"datasheet.pdf<br/>meta.json"| N2["节点 2<br/>PDF 结构化抽取"]
    N2 -->|"datasheet.json"| N3["节点 3<br/>recipe 选型 + 参数化"]
    N3 -->|"design.json<br/>（仅电路）"| N4["节点 4<br/>单次 agent 绘几何<br/>（geometry_base → design.json）"]
    N4 -->|"design.json<br/>（含 sch 几何）"| N5["节点 5<br/>build.js 门禁 + 截图"]
    N5 -->|"build_report ok"| N6["节点 6<br/>截图 + 人审核"]
    N5 -.->|"截图 + 不合格项<br/>唯一一次视觉自检<br/>只局部修补（不重画）<br/>最多 2 次构建（重试1次）"| N4
    N4 -.->|"有局部改动 / 需重试"| N5
    N6 -.->|"选型问题"| N3
    N6 -.->|"几何问题"| N4
    N6 -.->|"构建问题"| N5

    N1 -.->|"没有 LCSC<br/>最多追问 3 次"| R
    N2 -.->|"missing / conflicts"| H["硬停举手<br/>人工处理"]
    N3 -.->|"unresolved / 校验失败"| H
    N6 -.->|"人审通过"| D["交付 .eprj3 + 截图"]
```

每个节点的状态约定：

| 状态 | 含义 | 是否继续 |
| --- | --- | --- |
| `ok` | 产物已写入并通过校验 | 可以进入下一节点 |
| `needs_human` | 有未解决冲突或计划不过校验，需要人确认 | **停止**，不进入下一节点 |
| `failed` | 输入缺失、模型调用失败、产物不一致等可读错误 | **停止**，修正后重跑 |

---

## 3. 模块地图

| 文件 | 角色 | 说明 |
| --- | --- | --- |
| `__init__.py` | 包说明 | 节点清单与边界，供 `chipflow.workflow.*` 导入 |
| `datasheet.py` | 节点 1 的下载实现 | LCSC 编号解析、EasyEDA 器件接口、LCSC 手册页、PDF 链接挑选、下载 / 缓存 / sha256 校验 |
| `node1.py` | 节点 1 子图 + CLI | `START → intake ↔ ask_lcsc`；`interrupt()` 追问 LCSC |
| `pdf_prepare.py` | 节点 2 的 PDF 预处理 | 逐页文本、页面渲染图、内嵌图、`manifest.json`；不做 OCR |
| `datasheet_spec.py` | 节点 2 的结构契约 | `datasheet.json` 的 pydantic schema 与验收规则（`extra="forbid"`） |
| `node2_extract.py` | 节点 2 子图 + CLI | 提示词、JSON 解析、schema 校验、需求冲突、本地库引脚比对、重试与举手 |
| `recipe_prepare.py` | 节点 3 的目录生成 | 调 `recipe.js list --json`，把 recipe 摘要整理成 `recipe_catalog.json` |
| `node3_recipe.py` | 节点 3 子图 + CLI | 提示词、`recipe_plan` 校验、recipe 合并 / custom 落盘、连通性校验、`build.js --geometry` 校验与重试 |
| `node4_schematic.py` | 节点 4 子图 + CLI | 单次 agent 绘图（geometry_base → 开卷/联网/读图 → design.json）；节点 5 后 `--review` 读取截图与不合格项做唯一一次视觉自检 + 局部 patch（不重画） |
| `node5_build.py` | 节点 5 子图 + CLI | 调 `build.js --schematic-only`，应用图面文字规则并截图，读四组门禁，按 R3 判定 ok / redraw / needs_human |
| `node6_review.py` | 节点 6 子图 + CLI | 截图、人审 `interrupt()`、提示词、Agent 回退判断、`review_report.json` |
| `screenshot.py` | 共用截图封装 | `eda.js screenshot`，节点 5（返回节点 4 视觉自检）与节点 6（人审交付）共用，各自绑定 attempt |

六个节点各自定义自己的 State `TypedDict`（见第 12 节），通过 `work/` 目录下的 JSON 交接，不共享可变全局状态。

---

## 4. 运行前提

| 依赖 | 用途 | 说明 |
| --- | --- | --- |
| Python ≥ 3.11 + [uv](https://docs.astral.sh/uv/) | 运行入口与测试 | `uv sync` 按 `uv.lock` 安装 |
| Node.js ≥ 18 | 节点 2 引脚比对、节点 3 的 recipe / build、节点 5 `build.js`、节点 6 截图 | 调用 `eda.js` / `recipe.js` / `build.js` |
| [`easyeda-eprj3-skill`](https://github.com/easyeda/easyeda-eprj3-skill) | recipe 目录、recipe 合并、几何结构校验、构建、截图 | 默认找**仓库根目录**的 `easyeda-eprj3-skill/`；不在该位置时用 `CHIPFLOW_EPRJ3_SKILL` 指定 |
| 嘉立创 EDA Pro 客户端 | 节点 2 本地库引脚核对、节点 5 系统库构建、节点 6 截图 | 未启动时节点 2 可加 `--no-pins`；节点 5 / 6 的系统库器件与截图需要客户端 |
| DSH 模型凭据 | 节点 2 / 3 / 6 调模型 | 在 `.env` 里配置 `DEEPSEEK_API_KEY`；profile 从 `dsh/profiles/node2`、`node3`、`node6` 复制到 DSH home |

**常用环境变量**

| 变量 | 作用 | 默认 |
| --- | --- | --- |
| `DEEPSEEK_API_KEY` | DSH 调用模型的 API Key | 必填（节点 2 / 3 / 6） |
| `CHIPFLOW_MODEL` / `DSH_MODEL` / `DEEPSEEK_MODEL` | 覆盖模型 | `deepseek-chat`（节点 6 未设置时默认 `deepseek-flash`，用于读图） |
| `CHIPFLOW_PROVIDER` / `DSH_PROVIDER` | 覆盖 provider | `deepseek-official` |
| `CHIPFLOW_BASE_URL` / `DSH_BASE_URL` / `DEEPSEEK_BASE_URL` | 覆盖 API 端点 | 由 SDK 决定 |
| `CHIPFLOW_PROFILE` | 覆盖 dsh profile | 节点 2 / 3 / 6 分别为 `node2` / `node3` / `node6` |
| `CHIPFLOW_MAX_TOKENS` | 单次输出上限 | `12288` |
| `CHIPFLOW_DSH_HOME` | DSH 运行时 home | 仓库下 `.dsh-home/` |
| `CHIPFLOW_WORK_DIR` | 节点 1 产物根目录 | `work/node1` |
| `CHIPFLOW_EPRJ3_SKILL` | easyeda-eprj3-skill 路径 | `<repo>/easyeda-eprj3-skill` |
| `LCEDA_PRO_CLI` / `EASYEDA_PRO_CLI` | EDA CLI 绝对路径 | 自动从 PATH 探测 |
| `CHIPFLOW_PROFILES_DIR` | profile 源目录 | `<repo>/dsh/profiles` |
| `CHIPFLOW_AGENT` | 节点 4 绘图 agent（`dsh` / `codex`） | `dsh` |
| `CHIPFLOW_CODEX_PYTHON` | Codex 虚拟环境 Python（openai_codex SDK 所在） | `C:\Users\Administrator\Desktop\codex\.venv\Scripts\python.exe` |
| `CHIPFLOW_CODEX_MODEL` / `CHIPFLOW_CODEX_REASONING_EFFORT` | Codex 模型 / 思考强度 | `gpt-6.3-astra` / `medium` |
| `CHIPFLOW_CODEX_PROXY` | Codex 显式代理 | `http://127.0.0.1:7890` |
| `CHIPFLOW_CODEX_TIMEOUT` | Codex 单次调用超时秒数（可选） | 不设上限 |

> 模型连接参数不建议写死在代码里；DSH 节点统一走 `chipflow.agent.dsh` 的 `load_settings()`，
> 节点 4 的 Codex runner 走 `chipflow.agent.codex` 的 `load_settings()`（子进程中再调用 SDK）。

---

## 5. 快速开始

从**仓库根目录**执行：

```powershell
# 1) 安装依赖（Python 3.11+）
uv sync

# 2) 配置模型凭据（节点 2 / 3 需要）
Copy-Item .env.example .env
#   在 .env 中填入 DEEPSEEK_API_KEY

# 3) 如果 easyeda-eprj3-skill 不在仓库根目录，先指向它
$env:CHIPFLOW_EPRJ3_SKILL = "D:\path\to\easyeda-eprj3-skill"

# 节点 1：需求获取 + 下载数据手册（没给 LCSC 会被追问，最多 3 次）
uv run chipflow-node1 --requirement "12V 转 5V 2A 的 DCDC，主芯片 C42376977"

# 节点 2：PDF → datasheet.json（EasyEDA 未启动时加 --no-pins）
uv run chipflow-node2 --lcsc C42376977 --requirement "12V 转 5V 2A DCDC"

# 节点 3：datasheet.json → recipe 选型 + 参数化 → design.json
uv run chipflow-node3 --lcsc C42376977

# 节点 4：geometry_base → 单次 agent（开卷读门禁、联网搜画法、看手册图）→ design.json
uv run chipflow-node4 --lcsc C42376977
# 可选：用本地 Codex Agent（简短提示词，直接编辑 design.json 补全 sch）
uv run chipflow-node4 --lcsc C42376977 --agent codex

# 节点 5：build.js 构建 + 四组门禁 + 截图 → .eprj3 / build_attempt_<n>.json
uv run chipflow-node5 --lcsc C42376977

# 节点 4：节点 5 构建后唯一一次视觉自检 + 局部修补（读取节点 5 最新截图与不合格项，不重画）
uv run chipflow-node4 --lcsc C42376977 --review

# 若 --review 报告 changed=true，重跑节点 5（第 2 次构建）；然后节点 6
uv run chipflow-node5 --lcsc C42376977
uv run chipflow-node6 --lcsc C42376977
```

调试提示词、不调用模型：

```powershell
# 只拆解 PDF 并打印节点 2 的提示词
uv run chipflow-node2 --lcsc C42376977 --dump-prompt

# 只生成 recipe_catalog.json 并打印节点 3 的提示词
uv run chipflow-node3 --lcsc C42376977 --dump-prompt

# 只生成 recipe 目录
uv run chipflow-node3 --lcsc C42376977 --catalog-only
```

启动 LangGraph 开发服务器（注册 `hello` / `agent` / `research` / `node1` / `node2` / `node3`）：

```powershell
scripts\langgraph.cmd dev --no-browser --no-reload --port 2024
```

---

## 6. 产物布局

所有运行产物默认落在仓库的 `work/` 下（已 gitignore）：

```text
work/
├─ node1/<LCSC>/
│  ├─ requirement.json          # 需求留档：requirement / lcsc / captured_at
│  ├─ datasheet.pdf             # 数据手册原文
│  ├─ meta.json                 # 来源页、PDF URL、字节数、sha256、抓取时间
│  ├─ datasheet.json            # 节点 2 写入的结构化事实
│  └─ extraction_report.json    # 节点 2 的校验 / 重试 / 冲突记录
├─ node2/<LCSC>/
│  ├─ manifest.json             # 页数、每页文本字数、图片数、空文本页、渲染页
│  ├─ text/page-001.txt …       # 逐页文本层
│  ├─ pages/page-001.png …      # 逐页渲染图（给视觉模型核对图形）
│  └─ images/…                  # 页面内嵌图（可选）
└─ node3/<LCSC>/
   ├─ recipe_catalog.json       # 脚本预生成的 recipe 目录（agent 只读）
   ├─ datasheet.json            # 节点 2 结论的只读副本
   ├─ requirement.json          # 需求的只读副本
   ├─ design_base.json          # 空 design 骨架（可选）
   ├─ recipe_plan.json          # agent 的选型 + 参数化计划
   ├─ design.json               # 确定性代码落成的电路级设计（无几何）
   └─ recipe_report.json        # 策略 / 重试 / 耗时 / apply 说明 / 错误
└─ node4/<LCSC>/
   ├─ design.json               # 节点 4 产出的含 sch 几何设计（局部修补后会更新）
   ├─ geometry_base.json        # build.js --geometry 预生成的引脚局部坐标
   ├─ geometry_placed.json      # 纯 Python 换算的 pins[].sheetAt
   ├─ geometry_plan.json / geometry_report.json
   ├─ repair_report.json        # 节点 5 后唯一一次视觉自检 + 局部修补报告
   ├─ design.before_repair_<n>.json
   └─ review/attempt_<n>/       # 节点 5 截图副本（node4-vision read_image）
└─ node5/<LCSC>/
   ├─ build_attempt_<n>.json    # 每次构建的汇总门禁报告（不覆盖旧报告；含 screenshots/screenshot）
   ├─ build_raw_attempt_<n>.json# build.js 的原始报告
   ├─ build_exhausted.json      # 超过 2 次时的举手记录（可选）
   └─ attempt_<n>/
      ├─ design.json            # 本次构建用的设计快照
      ├─ screenshots/           # 节点 5 截图（返回节点 4 视觉自检）
      └─ <name>.eprj3           # build.js 生成的工程
└─ node6/<LCSC>/attempt_<n>/
   ├─ design.json              # 节点 5 设计快照的只读副本
   ├─ build_report.json        # 节点 5 构建报告的只读副本
   ├─ review_packet.json       # 人审包（.eprj3 / 截图 / 分数）
   ├─ review_report.json       # approved / rollback / clarify / failed
   └─ screenshots/P1.png       # 原理图截图
```

`work/node1` 可用 `--work-dir` 或 `CHIPFLOW_WORK_DIR` 覆盖；节点 2 的拆解材料目录可用 `--prepare-dir` 覆盖；节点 3 的输出目录可用 `--out-dir` 覆盖。

---

## 7. 节点 1：需求获取 + 数据手册下载

**图**：`START → intake`；`intake` 没有识别到 LCSC 时转 `ask_lcsc`，追问后回到 `intake`，最多 3 次。

**行为约定**

- 从需求文本里提取 LCSC 编号（`C` + 4~10 位数字；只写数字也接受），也可用 `--lcsc` 显式指定。
- 先把需求写入 `requirement.json`，**再**下载 PDF —— 即使下载失败，原始需求也不会丢。
- 下载流程：EasyEDA 公开器件接口 → LCSC 数据手册页 → 从页面里挑主手册 PDF → 校验 `%PDF-` 魔数并按 sha256 缓存。
- 网络类错误（超时 / 连接失败 / 429 / 5xx）重试 1 次；「页面没有 PDF」「下载到的不是 PDF」「查无器件」直接报错，不重试。
- 已缓存且 sha256 一致的 PDF 不再联网。

**输出**：`work/node1/<LCSC>/{requirement.json, datasheet.pdf, meta.json}`。

**退出码**：`0` 成功；`1` 下载失败 / 缺少 LCSC；`2` 非交互环境且没有任何输入。

```powershell
uv run chipflow-node1 --requirement "12V 转 5V 2A 的 DCDC，主芯片 C42376977"
uv run chipflow-node1 --lcsc C42376977 --requirement "12V 转 5V 2A DCDC"
```

---

## 8. 节点 2：数据手册结构化抽取

**流程**（`node2_extract.extract()`）：

1. 校验节点 1 的产物：PDF 存在、`%PDF-` 合法、sha256 / 字节数与 `meta.json` 一致。
2. `pdf_prepare` 把 PDF 拆成 `text/`、`pages/`、`images/` 与 `manifest.json`（纯脚本）。
3. 渲染提示词，调用 DSH Agent（profile `node2`；只取最终文本，不信任它写文件）。
4. 从文本里解析 JSON（容忍 Markdown 围栏与前后解释）。
5. 用 `datasheet_spec.validate_spec()` 做 schema + 验收规则校验（含五类图 `page` / `bbox` 校验）；失败时带错误清单**重试 1 次**。
6. 用 Python 按 `evidence` 五类图的 `page + bbox` 裁剪页面图，输出 `work/node2/<LCSC>/figures/<field>.png`；路径记入 `extraction_report.figure_crops`。
7. 叠加需求冲突检查与本地库引脚比对；有冲突 → `needs_human`。
8. 写 `datasheet.json` 与 `extraction_report.json`。

**`datasheet.json` 顶层字段**

| 字段 | 内容 |
| --- | --- |
| `part` | LCSC、厂商料号、厂商、拓扑（buck / boost / buck-boost / ldo / other）、一句话描述 |
| `vin` / `vout` / `iout` / `fsw` | 输入、输出、电流、开关频率；`vout.fixed` 为 bool（是否固定电压输出），`vout.typical_vout` 为典型输出电压数组（`fixed=false` 时必填非空），可调版本给 `vref` + `formula` |
| `pins` | 引脚号、名称、类型、功能；引脚号唯一 |
| `app_circuit` | 典型应用电路：元件、连接、文字描述、注意事项 |
| `layout_hints` / `tunable` / `protection` | 布局要点、可调参数白名单、保护特性 |
| `evidence` | 五类图的页号与像素框（`typical_application` / `package_reference` / `block_diagram` / `pcb_layout_guide` / `recommended_land_pattern`，不存在写 `null`；不再有 `pages`）、是否提取 / 使用页面图、文本来源（text / image / mixed）、空文本页 |
| `missing` / `conflicts` | 手册没写的字段、手册与本地库 / 需求的冲突 |

**关键规则**

- schema 用 `extra="forbid"`：多写字段直接判失败，避免下游拿到未约定字段。
- 页面级事实（`images_extracted`、`empty_text_pages`、`text_source`）以脚本的 `manifest.json` 为准，不让模型猜。
- 需求与手册冲突（例如需求 4A、手册最大 3A；需求 5V、手册固定 3.3V）不替用户改需求，写 `conflicts[]` 并硬停。
- 引脚比对调用 `easyeda-eprj3-skill/scripts/eda.js pins --lcsc` 读本地库；客户端不可用时只记 `pin_check=unavailable`，不阻塞。可用 `--no-pins` 显式跳过。
- **不做 OCR**：只处理有文本层的电子版 PDF；某页文本层为空时用渲染图核对图形，读不出就写进 `missing[]`。

**输出**：`work/node1/<LCSC>/datasheet.json`、`work/node1/<LCSC>/extraction_report.json`；拆解材料与五类图裁剪中间产物（`figures/*.png`）在 `work/node2/<LCSC>/`。

**退出码**：`0` 成功；`2` 需要人工接管（`needs_human`）或缺 LCSC；`1` 失败。

```powershell
uv run chipflow-node2 --lcsc C42376977
uv run chipflow-node2 --lcsc C42376977 --no-pins      # EasyEDA 未启动
uv run chipflow-node2 --lcsc C42376977 --dump-prompt  # 只看拆解结果与提示词
```

---

## 9. 节点 3：recipe 选型 + 参数化

**流程**（`node3_recipe.select()`）：

1. 校验节点 2 的硬门：`extraction_report.json` 的 `status=ok`、`conflicts=[]`，`datasheet.json` 有 `part`、拓扑合法、`pins` 非空。
2. `recipe_prepare` 调 `recipe.js list --json`，把 recipe 摘要写成 `recipe_catalog.json`。
3. 把输入物化到 `work/node3/<LCSC>/`（datasheet / requirement / design_base 副本），避免 agent 读到旧文件。
4. 渲染提示词，调用 DSH Agent（profile `node3`，只读）。
5. 解析 JSON + `validate_plan()` 校验；失败带错误重试 1 次。
6. Python 执行 `recipe.js apply`（或直接采用 `custom_design`）、绑定主 IC 引脚、写入参数、合并 `expect`。
7. 连通性校验 + `build.js --geometry` 结构校验；失败带错误重试 1 次。
8. 成功后写 `recipe_plan.json`、`design.json`、`recipe_report.json`。

**`recipe_plan.json`**

| 字段 | 内容 |
| --- | --- |
| `strategy` | `recipe`（复用模板）或 `custom`（没有模板能覆盖时自写电路） |
| `topology` | 必须等于 `datasheet.json.part.topology` |
| `base_recipes` | 按顺序合并的 recipe：`name`、`reason`、`params`、`net_renames` |
| `custom_design` | 自写电路的 `parts` / `blocks` / `powers` / `nets` / `expect` |
| `ic_binding` | 主 IC 的 `ref`、`lcsc`、`device`、`pins`（必须覆盖手册所有引脚号） |
| `parameterization` | 只改 `tunable` 白名单里的器件：`target`、`value`、`basis`、`evidence_pages` |
| `expect` | 去耦、分压等设计意图，供后续检查 |
| `unresolved` / `notes` | 会阻止生成可验证电路的问题（非空即硬停）/ 选型理由与不影响电路的信息 |

**确定性校验**

- `recipe_plan` 里出现 `sch` / `pcb` / `board` 任何几何字段 → 失败。
- recipe 名必须真实存在；`recipe` 与 `custom` 二选一。
- `ic_binding.pins` 的引脚号必须与 `datasheet.json.pins` 完全一致，不能发明引脚。
- `parameterization.value` 必须是「数字 + 可选单位」（如 `100k`、`10uF`、`4.7uH/0.5A`）。
- `unresolved[]` 非空 → `needs_human`，不进入节点 4。
- 连通性校验：非 NC 网络至少 2 个引脚；手册应用电路明确连接的外围必须真的接到主 IC 对应引脚，防止 recipe 模板漏掉 BST / SS / EN / PG 等外围。
- `build.js --geometry` 只校验符号 / 封装 / 引脚声明；主 IC 引脚数与模板不符时，节点 3 会按手册引脚重建 symbol，并临时换成可离线生成的封装，**仅为通过结构校验**；真正的封装与料号由节点 4 标准化。

**输出**：`work/node3/<LCSC>/{recipe_catalog.json, recipe_plan.json, design.json, recipe_report.json}` 以及输入副本。

**退出码**：`0` 成功；`2` 需要人工接管（`needs_human`）或缺 LCSC；`1` 失败。

```powershell
uv run chipflow-node3 --lcsc C42376977
uv run chipflow-node3 --lcsc C42376977 --dump-prompt   # 只看 recipe 目录与提示词
uv run chipflow-node3 --lcsc C42376977 --catalog-only  # 只生成 recipe 目录
```

---

## 10. 节点 5：build.js 构建门禁

**流程**（`node5_build.build()`）：

1. 校验节点 4 的 `design.json` 存在且含 `sch` 几何（没有几何不消耗构建次数）。
2. `attempt = 已有 build_attempt_*.json 的最大编号 + 1`，上限 2 次（首次 + 仅允许重试 1 次）。
3. 新建 `attempt_<n>/`，把 `design.json` 快照复制进去。
4. 跑 `build.js --design ... --dir attempt_<n> --schematic-only --force --report ...`。
5. 应用图面文字规则（器件只显示值、隐藏网络名），调 `eda.js screenshot` 截图（失败只记录，不改变构建结论）。
6. 从报告读取 validate / ERC / intent / lint（+ 客户端 schDrc / audit）。
7. 判定 `ok` / `redraw` / `needs_human`，写 `build_attempt_<n>.json`（含 `screenshots` / `screenshot`）。

**阈值**：第 1 次要求 lint 100 分；第 2 次（唯一一次重试）不再要求 lint 分数，
只要没有 error 且 audit 通过即通过；validate / ERC / intent / lint / audit / schDrc
的 error 始终必须为 0。失败只带截图、`findings` 与 `redraw_suggestions` 回节点 4；
节点 4 做**唯一一次**视觉自检并只对有问题的地方做局部修补（不重画），由调用方重跑节点 5。
节点 5 不做半自动修复。第 2 次仍有 error → `needs_human`。

**图面文字**：构建后统一修补 `.esch2`：器件只显示器件值（无值不显示），隐藏网络名（导线 `NET` 保留网名用于电气连接）。

**输出**：`work/node5/<LCSC>/{build_attempt_<n>.json, attempt_<n>/<name>.eprj3, attempt_<n>/screenshots/}`。

**退出码**：`0` 通过；`3` 回节点 4 做视觉自检与局部修补；`2` 举手交人；`1` 环境 / 输入失败。

```powershell
uv run chipflow-node5 --lcsc C42376977
```

细节见 [docs/node5-build-gate.md](../../../docs/node5-build-gate.md)。

---

## 11. 节点 6：截图 + 人审核

**流程**（`node6_review.prepare()` → 人审 → `approve()` / `judge()`）：

1. 校验节点 5 最新报告 `status=ok`，工程目录与 `.eprj3` 存在。
2. 新建 `work/node6/<LCSC>/attempt_<n>/`，复制设计快照与构建报告。
3. 调 `eda.js screenshot` 生成原理图截图（失败重试 1 次）。
4. `interrupt()` 交人审：`p` 通过，或输入修改意见。
5. 通过 → 签字交付；修改意见 → Agent（profile `node6`，只读 + 读图）判断回退目标：
   选型 / 参数 → 节点 3，几何 / 走线 → 节点 4，构建 / 门禁 → 节点 5。
6. Agent 输出不可用或意见无法定位 → `needs_human`，不猜。

**输出**：`work/node6/<LCSC>/attempt_<n>/{screenshots/, review_packet.json,
review_report.json}`。

**退出码**：`0` 通过交付；`3` 回退；`2` 举手交人；`1` 失败。

```powershell
uv run chipflow-node6 --lcsc C42376977              # 交互人审
uv run chipflow-node6 --lcsc C42376977 --approve    # 人已明确通过
uv run chipflow-node6 --lcsc C42376977 --feedback "R1 和 D1 重叠"
```

细节见 [docs/node6-screenshot-review.md](../../../docs/node6-screenshot-review.md)。

---

## 12. 状态与错误语义

五个节点分别定义 State（`Node1State` / `Node2State` / `Node3State` / `Node5State` /
`Node6State`），按约定复用键名：

| 键 | 写入节点 | 含义 |
| --- | --- | --- |
| `lcsc` / `requirement` | 1 | 器件编号与需求原文 |
| `work_dir` | 1 / 2 / 3 | 节点 1 产物根目录 |
| `datasheet` | 1 | 下载结果（路径、sha256、字节数、来源页等，不含 PDF 正文） |
| `datasheet_spec` | 2 | 结构化数据手册结论 |
| `extraction_report` | 2 | 节点 2 的校验 / 冲突 / 耗时记录 |
| `recipe_catalog` / `recipe_plan` / `design` | 3 | recipe 目录、选型计划、电路级设计 |
| `recipe_report` | 3 | 节点 3 的策略 / 重试 / apply / 耗时记录 |
| `design_path` / `attempt` | 5 | 节点 4 的设计路径与本次构建序号 |
| `build_report` | 5 | 四组门禁、评分、findings、局部修补建议、截图 |
| `review_packet` / `review_report` | 6 | 人审包与最终审核结论 |
| `status` / `error` | 1 / 2 / 3 / 5 / 6 | 本次运行结果与可读错误 |

**「举手」不是重试**：重试只针对「输出格式 / 字段校验不过」；缺引脚、引脚冲突、需求与手册冲突、计划里缺少关键公式等情况，直接停下来等人处理。`extraction_report.json` 与 `recipe_report.json` 会保留完整的错误清单、尝试次数与耗时，便于复盘。

**节点之间没有自动编排**：`langgraph.json` 把五个子图分别注册；`needs_human` /
`failed` 时后续节点不会自动运行。

---

## 13. 测试

```powershell
uv run pytest -q
```

测试全部离线：网络、模型、EDA 客户端都通过注入点替换。

| 测试文件 | 覆盖内容 |
| --- | --- |
| `tests/test_datasheet.py` | LCSC 解析、PDF 链接挑选、缓存命中、重试与错误 |
| `tests/test_node1.py` | 节点 1 子图、`interrupt()` 追问、CLI |
| `tests/test_pdf_prepare.py` | PDF 拆页、空文本页、内嵌图、`manifest.json` |
| `tests/test_datasheet_spec.py` | `datasheet.json` schema 与验收规则 |
| `tests/test_node2.py` | 抽取管线、JSON 容错、重试、需求 / 引脚冲突、CLI |
| `tests/test_node3.py` | recipe 计划校验、组装、连通性、重试；3 个真实 `recipe.js` / `build.js` 集成测试 |
| `tests/test_node4.py` | 单次绘图（geometry_base → 开卷/联网/读图 → design.json）、纯 Python sheetAt 换算、无 lint/构建/截图自检、节点 5 后视觉自检与局部 patch（一次限制、失败保留原文件）、profile、Codex Agent 简短提示词与 design.json 直接编辑/校验/失败恢复 |
| `tests/test_codex_agent.py` | Codex runner 默认配置（gpt-6.3-astra / medium / 7890 显式代理）、环境变量覆盖、子进程协议与错误回传 |
| `tests/test_node5.py` | 阈值 / 门禁判定、尝试次数、findings 与局部修补建议、构建后截图写入报告、截图失败只记录；1 个真实 `build.js` 集成测试 |
| `tests/test_node6.py` | 截图成功 / 失败、人审包、通过 / 回退 / clarify、重试、`interrupt()` 与图路由 |

> `test_node3.py` 中 3 个集成测试与 `test_node5.py` 的真实 `build.js` 用例需要
> **Node.js** 和 **easyeda-eprj3-skill**；skill 不在仓库根目录时，先设置
> `CHIPFLOW_EPRJ3_SKILL`，否则这些集成测试会失败（其余测试不受影响）。

---

## 14. 设计文档与后续

节点级设计与提示词细节：

- [节点 2：数据手册结构化抽取](../../../docs/node2-datasheet-extraction.md)
- [节点 3：recipe 选型 + 参数化](../../../docs/node3-recipe-selection.md)
- [节点 4：器件标准化（原节点 4，已并入节点 3；开发 plan）](../../../docs/node4-component-selection.md)
- [节点 5：build.js 构建门禁](../../../docs/node5-build-gate.md)
- [节点 6：截图 + 人审核](../../../docs/node6-screenshot-review.md)

**当前边界**

- 只处理**电子版 PDF**（有文本层），不处理扫描件与手写件。
- 节点 3 只产出**电路级** `design.json`，不产出 `sch` / `pcb` / `board` 几何。
- recipe 合并后的 symbol / footprint 适配只为通过结构校验，不代表最终封装或料号。
- 节点 4 绘图阶段不跑 `build.js --plan` / lint 自检 / 截图；构建、门禁与截图由节点 5 完成，
  节点 4 只在节点 5 构建后做唯一一次视觉自检 + 局部修补（不重画）。
- 节点 5 / 6 只构建原理图（`--schematic-only`），当前不绘制 PCB。

**下一步**（与根 README 路线图一致）

- [ ] 节点 4：Agent 绘制原理图几何（`sch` 几何写入 `design.json`）
- [ ] 把节点 1–6 合成一条带人审门与回退环的 LangGraph 总状态机
- [ ] 几何收敛后再进入 PCB 链路
