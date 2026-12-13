<div align="center">

# 芯流 ChipFlow · DCDC 工作流节点

**`src/chipflow/workflow`（Python 包 `chipflow.workflow`）**

一句需求 + 一个 LCSC 编号 → 数据手册 PDF → 结构化事实 → 电路级 `design.json`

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
- [10. 状态与错误语义](#10-状态与错误语义)
- [11. 测试](#11-测试)
- [12. 设计文档与后续](#12-设计文档与后续)

---

## 1. 它是什么

本目录是 ChipFlow 的 **DCDC 电源链路**实现（仓库标准路径 `src/chipflow/workflow/`）：把一句自然语言需求和一个 LCSC 器件编号，加工成下游可以继续使用的结构化设计输入。

当前已落地三个节点：

| 节点 | 一句话职责 | 是否需要模型 | 核心产物 |
| --- | --- | --- | --- |
| 节点 1 | 需求留档 + 下载芯片数据手册 PDF | 否（纯脚本） | `datasheet.pdf`、`meta.json` |
| 节点 2 | 把 PDF 抽取成结构化数据手册结论 | 是（DSH Agent，profile `node2`） | `datasheet.json`、`extraction_report.json` |
| 节点 3 | 选 recipe、落参数、生成电路级设计 | 是（DSH Agent，profile `node3`） | `recipe_plan.json`、`design.json`、`recipe_report.json` |

**设计约束**（与根 README 的「古法编程」一致）：

- **脚本优先**：下载、PDF 拆页、schema 校验、recipe 合并、几何结构校验都由确定性代码完成，模型只在节点内部做它擅长的判断。
- **产物落盘**：节点之间只通过磁盘上的 JSON 交换状态，不靠模型记忆。
- **不猜、不补**：手册没写的内容写 `missing[]`；冲突写 `conflicts[]`；解决不了就**硬停「举手」**，不带着错误进入下一节点。
- **边界明确**：本目录不写 `sch` / `pcb` / `board` 几何，不做 OCR，不选备选料（节点 4 负责），不替用户修改需求。

> 当前形态是**三个独立的 LangGraph 子图**，通过 `langgraph.json` 分别注册为 `node1` / `node2` / `node3`，由命令行按顺序串起来；一条或多条链路合成一张总状态机的工作仍在路线图上。

---

## 2. 节点流水线

```mermaid
flowchart LR
    R["一句需求<br/>+ LCSC 编号"] --> N1["节点 1<br/>需求获取 + PDF 下载"]
    N1 -->|"datasheet.pdf<br/>meta.json"| N2["节点 2<br/>PDF 结构化抽取"]
    N2 -->|"datasheet.json"| N3["节点 3<br/>recipe 选型 + 参数化"]
    N3 -->|"design.json<br/>（仅电路）"| N4["节点 4（规划中）<br/>器件标准化选型"]

    N1 -.->|"没有 LCSC<br/>最多追问 3 次"| R
    N2 -.->|"missing / conflicts"| H["硬停举手<br/>人工处理"]
    N3 -.->|"unresolved / 校验失败"| H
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

三个节点各自定义自己的 State `TypedDict`（见第 10 节），通过 `work/` 目录下的 JSON 交接，不共享可变全局状态。

---

## 4. 运行前提

| 依赖 | 用途 | 说明 |
| --- | --- | --- |
| Python ≥ 3.11 + [uv](https://docs.astral.sh/uv/) | 运行入口与测试 | `uv sync` 按 `uv.lock` 安装 |
| Node.js ≥ 18 | 节点 2 引脚比对、节点 3 的 recipe / build | 调用 `eda.js` / `recipe.js` / `build.js` |
| [`easyeda-eprj3-skill`](https://github.com/easyeda/easyeda-eprj3-skill) | recipe 目录、recipe 合并、几何结构校验 | 默认找**仓库根目录**的 `easyeda-eprj3-skill/`；不在该位置时用 `CHIPFLOW_EPRJ3_SKILL` 指定 |
| 嘉立创 EDA Pro 客户端 | 节点 2 用本地库核对引脚 | 只有引脚比对需要；未启动时加 `--no-pins` 跳过 |
| DSH 模型凭据 | 节点 2 / 3 调模型 | 在 `.env` 里配置 `DEEPSEEK_API_KEY`；profile 从 `dsh/profiles/node2`、`dsh/profiles/node3` 复制到 DSH home |

**常用环境变量**

| 变量 | 作用 | 默认 |
| --- | --- | --- |
| `DEEPSEEK_API_KEY` | DSH 调用模型的 API Key | 必填（节点 2 / 3） |
| `CHIPFLOW_MODEL` / `DSH_MODEL` / `DEEPSEEK_MODEL` | 覆盖模型 | `deepseek-chat` |
| `CHIPFLOW_PROVIDER` / `DSH_PROVIDER` | 覆盖 provider | `deepseek-official` |
| `CHIPFLOW_BASE_URL` / `DSH_BASE_URL` / `DEEPSEEK_BASE_URL` | 覆盖 API 端点 | 由 SDK 决定 |
| `CHIPFLOW_PROFILE` | 覆盖 dsh profile | 节点 2 / 3 分别为 `node2` / `node3` |
| `CHIPFLOW_MAX_TOKENS` | 单次输出上限 | `12288` |
| `CHIPFLOW_DSH_HOME` | DSH 运行时 home | 仓库下 `.dsh-home/` |
| `CHIPFLOW_WORK_DIR` | 节点 1 产物根目录 | `work/node1` |
| `CHIPFLOW_EPRJ3_SKILL` | easyeda-eprj3-skill 路径 | `<repo>/easyeda-eprj3-skill` |
| `LCEDA_PRO_CLI` / `EASYEDA_PRO_CLI` | EDA CLI 绝对路径 | 自动从 PATH 探测 |
| `CHIPFLOW_PROFILES_DIR` | profile 源目录 | `<repo>/dsh/profiles` |

> 模型连接参数不建议写死在代码里；节点内统一走 `chipflow.agent.dsh` 的 `load_settings()`。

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
5. 用 `datasheet_spec.validate_spec()` 做 schema + 验收规则校验；失败时带错误清单**重试 1 次**。
6. 叠加需求冲突检查与本地库引脚比对；有冲突 → `needs_human`。
7. 写 `datasheet.json` 与 `extraction_report.json`。

**`datasheet.json` 顶层字段**

| 字段 | 内容 |
| --- | --- |
| `part` | LCSC、厂商料号、厂商、拓扑（buck / boost / buck-boost / ldo / other）、一句话描述 |
| `vin` / `vout` / `iout` / `fsw` | 输入、输出、电流、开关频率；固定输出版本给 `fixed`，可调版本给 `vref` + `formula` |
| `pins` | 引脚号、名称、类型、功能；引脚号唯一 |
| `app_circuit` | 典型应用电路：元件、连接、文字描述、注意事项 |
| `layout_hints` / `tunable` / `protection` | 布局要点、可调参数白名单、保护特性 |
| `evidence` | 来源页码、是否提取 / 使用页面图、文本来源（text / image / mixed）、空文本页 |
| `missing` / `conflicts` | 手册没写的字段、手册与本地库 / 需求的冲突 |

**关键规则**

- schema 用 `extra="forbid"`：多写字段直接判失败，避免下游拿到未约定字段。
- 页面级事实（`images_extracted`、`empty_text_pages`、`text_source`）以脚本的 `manifest.json` 为准，不让模型猜。
- 需求与手册冲突（例如需求 4A、手册最大 3A；需求 5V、手册固定 3.3V）不替用户改需求，写 `conflicts[]` 并硬停。
- 引脚比对调用 `easyeda-eprj3-skill/scripts/eda.js pins --lcsc` 读本地库；客户端不可用时只记 `pin_check=unavailable`，不阻塞。可用 `--no-pins` 显式跳过。
- **不做 OCR**：只处理有文本层的电子版 PDF；某页文本层为空时用渲染图核对图形，读不出就写进 `missing[]`。

**输出**：`work/node1/<LCSC>/datasheet.json`、`work/node1/<LCSC>/extraction_report.json`；拆解材料在 `work/node2/<LCSC>/`。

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

## 10. 状态与错误语义

三个节点分别定义 State（`Node1State` / `Node2State` / `Node3State`），按约定复用键名：

| 键 | 写入节点 | 含义 |
| --- | --- | --- |
| `lcsc` / `requirement` | 1 | 器件编号与需求原文 |
| `work_dir` | 1 / 2 / 3 | 节点 1 产物根目录 |
| `datasheet` | 1 | 下载结果（路径、sha256、字节数、来源页等，不含 PDF 正文） |
| `datasheet_spec` | 2 | 结构化数据手册结论 |
| `extraction_report` | 2 | 节点 2 的校验 / 冲突 / 耗时记录 |
| `recipe_catalog` / `recipe_plan` / `design` | 3 | recipe 目录、选型计划、电路级设计 |
| `recipe_report` | 3 | 节点 3 的策略 / 重试 / apply / 耗时记录 |
| `status` / `error` | 1 / 2 / 3 | 本次运行结果与可读错误 |

**「举手」不是重试**：重试只针对「输出格式 / 字段校验不过」；缺引脚、引脚冲突、需求与手册冲突、计划里缺少关键公式等情况，直接停下来等人处理。`extraction_report.json` 与 `recipe_report.json` 会保留完整的错误清单、尝试次数与耗时，便于复盘。

**节点之间没有自动编排**：`langgraph.json` 把三个子图分别注册；`needs_human` / `failed` 时后续节点不会自动运行。

---

## 11. 测试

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

> `test_node3.py` 中 3 个集成测试需要 **Node.js** 和 **easyeda-eprj3-skill**；skill 不在仓库根目录时，先设置 `CHIPFLOW_EPRJ3_SKILL`，否则这 3 个测试会失败（其余测试不受影响）。

---

## 12. 设计文档与后续

节点级设计与提示词细节：

- [节点 2：数据手册结构化抽取](../../../docs/node2-datasheet-extraction.md)
- [节点 3：recipe 选型 + 参数化](../../../docs/node3-recipe-selection.md)
- [节点 4：器件标准化选型（开发 plan）](../../../docs/node4-component-selection.md)

**当前边界**

- 只处理**电子版 PDF**（有文本层），不处理扫描件与手写件。
- 节点 3 只产出**电路级** `design.json`，不产出 `sch` / `pcb` / `board` 几何。
- recipe 合并后的 symbol / footprint 适配只为通过结构校验，不代表最终封装或料号。
- 节点 4（器件标准化选型）尚未实现；当前链路止于 `design.json`。

**下一步**（与根 README 路线图一致）

- [ ] 节点 4：器件标准化选型（基础库优先、库存与替代料）
- [ ] 节点 5 及以后：几何生成与 DRC
- [ ] 把节点 1–N 合成一条带人审门的 LangGraph 总状态机
