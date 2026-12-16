# 节点 2 Schema 参考（datasheet.json / Node2State）

> 对应实现：
> - `src/chipflow/workflow/node2_extract.py`（管线、`Node2State`、`extraction_report.json`）
> - `src/chipflow/workflow/datasheet_spec.py`（`datasheet.json` 的 pydantic 模型与校验规则）
>
> 所有模型均为 `extra="forbid"`：出现未定义字段直接判校验失败。
> 数组字段收到 `null` 统一按 `[]` 处理；可选文本字段收到 `null` 统一按 `""` 处理。

---

## 一、`datasheet.json`（=`DatasheetSpec`）字段说明

落盘路径：`work/node1/<LCSC>/datasheet.json`。
由 agent 输出、经 `parse_agent_json` → `_normalize_evidence` → `validate_spec` 校验后，由 `crop_evidence_figures()` 裁剪五类图中间产物，再落盘；校验失败会带错误清单重试 1 次，仍失败则 `status="failed"`。

### 1.1 顶层

| 字段 | 类型 | 必填 | 默认 | 含义 / 校验 |
| --- | --- | --- | --- | --- |
| `part` | `Part` | 是 | — | 芯片标识与拓扑 |
| `vin` | `Vin` | 是 | — | 输入电压范围 |
| `vout` | `Vout` | 是 | — | 输出电压特性（固定或可调） |
| `iout` | `Iout` | 是 | — | 输出电流能力 |
| `fsw` | `Fsw` | 否 | `Fsw()` | 开关频率 |
| `pins` | `list[Pin]` | 是 | — | 引脚表 |
| `app_circuit` | `AppCircuit` | 否 | `AppCircuit()` | 典型应用电路 |
| `layout_hints` | `list[str]` | 否 | `[]` | Layout 提示，最多 5 条（提示词约束） |
| `tunable` | `list[Tunable]` | 否 | `[]` | 可调参数白名单 |
| `protection` | `list[str]` | 否 | `[]` | 保护功能名称列表 |
| `evidence` | `Evidence` | 是 | — | 来源证据（五类图的页号/像素框、图文来源） |
| `missing` | `list[Missing]` | 否 | `[]` | 手册未给出 / 无法确认的字段清单 |
| `conflicts` | `list[Conflict]` | 否 | `[]` | 冲突清单；非空 → 节点 2 返回 `needs_human` |

### 1.2 `part`（`Part`）

| 字段 | 类型 | 必填 | 默认 | 含义 / 校验 |
| --- | --- | --- | --- | --- |
| `lcsc` | `str` | 是 | — | LCSC 编号；必须等于节点 1 的 `lcsc`（忽略大小写） |
| `mfr_pn` | `str` | 是 | — | 原厂型号；去空白后不能为空 |
| `manufacturer` | `str` | 否 | `""` | 厂商名（`null` 归一为 `""`） |
| `topology` | `Literal` | 是 | — | 拓扑：`buck` / `boost` / `buck-boost` / `ldo` / `other`；入参转小写，不能为空 |
| `description` | `str` | 否 | `""` | 一句话摘要（输入范围、输出、电流、封装） |

### 1.3 `vin`（`Vin`）

| 字段 | 类型 | 必填 | 默认 | 含义 / 校验 |
| --- | --- | --- | --- | --- |
| `min` | `float` | 是 | — | 最小输入电压；必须 > 0 |
| `max` | `float` | 是 | — | 最大输入电压；必须 > 0 且 `min < max` |
| `unit` | `str` | 否 | `"V"` | 单位标注（数值统一基本单位） |

### 1.4 `vout`（`Vout`）

| 字段 | 类型 | 必填 | 默认 | 含义 / 校验 |
| --- | --- | --- | --- | --- |
| `settable` | `bool` | 是 | — | 输出是否可调（`true` 可调 / `false` 固定） |
| `fixed` | `bool` | 是 | — | 是否为固定电压输出（`true` 固定 / `false` 非固定） |
| `typical_vout` | `list[float]` | 否 | `[]` | 手册典型输出电压数组；`null` 归一为 `[]`。`fixed=false` 时必须非空，列出典型输出电压；`fixed=true` 时把手册给出的固定输出电压也写入（如 `[5.0]`，未给可写 `[]` + `missing[]`）；每项必须为正数 |
| `vref` | `float \| None` | 否 | `None` | 反馈基准电压；`settable=true` 时必须为正数 |
| `vref_unit` | `str` | 否 | `"V"` | `vref` 单位标注 |
| `formula` | `str \| None` | 否 | `None` | 输出电压公式；`settable=true` 时去空白后不能为空 |
| `unit` | `str` | 否 | `"V"` | 输出电压单位标注 |

> `vout` 校验：`settable=true` 时要求正数 `vref` 与非空 `formula`；`typical_vout` 每项 > 0；`fixed=false` 时 `typical_vout` 不能为空。原 `fixed` 的数值类型已改为 bool。

### 1.5 `iout`（`Iout`）

| 字段 | 类型 | 必填 | 默认 | 含义 / 校验 |
| --- | --- | --- | --- | --- |
| `max` | `float` | 是 | — | 最大输出电流；必须 > 0 |
| `unit` | `str` | 否 | `"A"` | 单位标注 |

### 1.6 `fsw`（`Fsw`）

| 字段 | 类型 | 必填 | 默认 | 含义 / 校验 |
| --- | --- | --- | --- | --- |
| `typ` | `float \| None` | 否 | `None` | 典型开关频率（手册未给写 `null`） |
| `unit` | `str` | 否 | `"kHz"` | 单位标注 |
| `adjustable` | `bool` | 否 | `False` | 频率是否可由外部电阻/同步信号调节 |

### 1.7 `pins[]`（`Pin`）

| 字段 | 类型 | 必填 | 默认 | 含义 / 校验 |
| --- | --- | --- | --- | --- |
| `num` | `str` | 是 | — | 引脚号；数字入参自动转字符串；全表 `num` 唯一（重复 → 校验失败） |
| `name` | `str` | 是 | — | 引脚名；去空白后不能为空 |
| `type` | `Literal` | 否 | `"passive"` | 引脚类型：`passive` / `input` / `output` / `power` / `ground` / `nc`；入参转小写 |
| `function` | `str` | 是 | — | 功能说明（≤80 字）；去空白后不能为空 |

### 1.8 `app_circuit`（`AppCircuit`）

| 字段 | 类型 | 必填 | 默认 | 含义 / 校验 |
| --- | --- | --- | --- | --- |
| `components` | `list[AppComponent]` | 否 | `[]` | 典型应用电路元件清单 |
| `description` | `str` | 否 | `""` | 应用电路文字描述（无法确认的图形信息降级写这里） |
| `notes` | `list[str]` | 否 | `[]` | 应用电路/Layout 说明，最多 3 条（提示词约束） |

- 硬规则：`components` 与 `description` 至少一个非空。
- 硬规则：`evidence.images_extracted=false` 时 `description` 必须非空。

`components[]`（`AppComponent`）：

| 字段 | 类型 | 必填 | 默认 | 含义 / 校验 |
| --- | --- | --- | --- | --- |
| `ref` | `str` | 是 | — | 位号，如 `R1`、`L1`、`C2` |
| `kind` | `Literal` | 是 | — | 元件类别：`resistor` / `capacitor` / `inductor` / `diode` / `ic` / `connector` / `other`；入参转小写 |
| `value` | `str \| None` | 否 | `None` | 元件值（字符串，如 `"10k"`、`"10uH"`）；不得编造，未知写 `null` |
| `connects` | `list[str]` | 否 | `[]` | 所连接的节点/网络名列表（如 `["VOUT", "FB"]`） |

### 1.9 `tunable[]`（`Tunable`）

| 字段 | 类型 | 必填 | 默认 | 含义 / 校验 |
| --- | --- | --- | --- | --- |
| `ref` | `str` | 是 | — | 可调元件位号（对应 `app_circuit.components[].ref`） |
| `affects` | `str` | 是 | — | 影响的量（如 `vout`、`fsw`、`soft_start`、`current_limit`、`compensation`） |
| `range` | `list[str]` | 否 | `[]` | 允许范围（字符串形式，如 `["10k", "100k"]`）；最多 5 条 `tunable`（提示词约束） |
| `formula` | `str \| None` | 否 | `None` | 计算/选型公式 |

### 1.10 `evidence`（`Evidence`）

> `evidence.pages` 字段已移除（`Evidence` 为 `extra="forbid"`，再输出 `pages` 会判校验失败）。
> 五类图字段均为**必填但可为 `null`**：手册中不存在或无法定位的图写 `null`，并在 `missing[]` 说明。

| 字段 | 类型 | 必填 | 默认 | 含义 / 校验 |
| --- | --- | --- | --- | --- |
| `typical_application` | `FigureEvidence \| None` | 是 | — | Typical Application（典型应用电路）图所在页号与像素框 |
| `package_reference` | `FigureEvidence \| None` | 是 | — | Package reference（封装参考）图所在页号与像素框 |
| `block_diagram` | `FigureEvidence \| None` | 是 | — | Block Diagram（功能框图）所在页号与像素框 |
| `pcb_layout_guide` | `FigureEvidence \| None` | 是 | — | PCB Layout Guide（PCB 布局指南）图所在页号与像素框 |
| `recommended_land_pattern` | `FigureEvidence \| None` | 是 | — | Recommended land pattern 封装图及 NOTE 所在页号与像素框（同一个框同时覆盖封装图与 NOTE） |
| `images_extracted` | `bool` | 否 | `False` | PDF 内嵌图是否成功提取；**以 manifest 为准，脚本覆盖写入** |
| `images_used` | `bool` | 否 | `False` | agent 是否真的读取并使用了页面图；无渲染页或报告 `image_input_unsupported` 时脚本强制为 `False` |
| `text_source` | `Literal` | 否 | `"text"` | 文本来源：`text` / `image` / `mixed`；**以 manifest 空文本页比例为准覆盖写入** |
| `empty_text_pages` | `list[int]` | 否 | `[]` | 文本层为空的页码列表（整页图）；**以 manifest 为准覆盖写入** |

`FigureEvidence`（五类图对象）：

| 字段 | 类型 | 必填 | 默认 | 含义 / 校验 |
| --- | --- | --- | --- | --- |
| `page` | `int` | 是 | — | 图所在页号，必须在 `1..manifest.pages` 内（越界 → 校验失败） |
| `bbox` | `list[int]` | 是 | — | 像素框 `[x0, y0, x1, y1]`，相对 `pages/page-XXX.png`（按 `manifest.dpi` 渲染，默认 150 DPI，左上角为原点）；必须恰好 4 个整数，且 `0 <= x0 < x1`、`0 <= y0 < y1`；提供 `page_sizes`（manifest 每页 `width`/`height`）时还要求 `x1 <= width`、`y1 <= height` |

**图形裁剪中间产物**：校验通过后，节点 2 的 `crop_evidence_figures()` 按每个非空 `FigureEvidence` 的 `page` + `bbox`（像素坐标按 `dpi/72` 换算成 PDF 页面坐标）用 PyMuPDF 裁剪输出 `work/node2/<LCSC>/figures/<field>.png`（字段名如 `typical_application.png`、`recommended_land_pattern.png`）；每次裁剪前清理旧 PNG。裁剪失败 → `status="failed"`。

### 1.11 `missing[]`（`Missing`）

| 字段 | 类型 | 必填 | 默认 | 含义 / 校验 |
| --- | --- | --- | --- | --- |
| `field` | `str` | 是 | — | 缺失/未确认的字段名；特殊值 `"image_input_unsupported"` 表示模型不支持读图 |
| `reason` | `str` | 是 | — | 缺失原因说明 |

### 1.12 `conflicts[]`（`Conflict`）

| 字段 | 类型 | 必填 | 默认 | 含义 / 校验 |
| --- | --- | --- | --- | --- |
| `kind` | `Literal` | 是 | — | 冲突类型：`pin_count` / `pin_number` / `pin_name` / `value` / `requirement` |
| `detail` | `str` | 是 | — | 冲突详情 |

节点 2 会在此列表上追加两类由脚本产生的冲突（按 `kind+detail` 去重）：
- 需求冲突（`check_requirement`）：需求电流 > `iout.max`；或 `vout.fixed=true` 且 `vout.typical_vout` 非空时，需求电压与任一固定输出电压偏差都 > `max(0.05, 该电压*1%)`。
- 引脚比对冲突（`compare_pins`）：手册 `pins` 与本地库 `eda.js pins --lcsc` 的数量/引脚号集合/同号引脚名不一致（名称归一化忽略大小写、`N/C`→`NC`、去 `~`、空白、`_`、`-`）。

---

## 二、`extraction_report.json` 字段说明

落盘路径：`work/node1/<LCSC>/extraction_report.json`（成功抽取后才会写 `datasheet_path`）。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `lcsc` | `str` | 归一化后的 LCSC 编号 |
| `requirement` | `str` | 需求原文（state 传入或回退读 `requirement.json`） |
| `pdf` | `str` | 数据手册 PDF 路径 |
| `pdf_url` | `str` | 节点 1 `meta.json` 记录的 PDF 来源 URL（可能为空） |
| `pdf_sha256` | `str` | PDF 实际 sha256（已与 `meta.json` 校验一致） |
| `pdf_pages` | `int` | PDF 页数（来自 manifest） |
| `prepare_dir` | `str` | PDF 拆解材料目录（`work/node2/<LCSC>`） |
| `attempts` | `int` | agent 调用次数（1 或 2） |
| `pin_check` | `"ok" \| "conflict" \| "unavailable"` | 本地库引脚比对结果；不可用时继续但标注未验证 |
| `images_extracted` | `bool` | 是否提取到内嵌图（来自 manifest） |
| `images_used` | `bool` | agent 是否使用页面图（来自 `evidence.images_used`） |
| `text_source` | `"text" \| "image" \| "mixed"` | 文本来源（来自归一化后的 evidence） |
| `empty_text_pages` | `list[int]` | 空文本页列表（来自 manifest） |
| `figure_crops` | `dict[str, str]` | 五类图裁剪产物路径映射 `{字段名: PNG 路径}`（如 `{"typical_application": "work/node2/<LCSC>/figures/typical_application.png"}`）；`null` 的图不出现；裁剪失败时为空且 `status="failed"` |
| `missing` | `list[Missing]` | 抄录自 `datasheet.json.missing` |
| `conflicts` | `list[Conflict]` | 合并 agent 冲突、需求冲突、引脚冲突并去重后的最终清单 |
| `errors` | `list[str]` | 最后一次校验错误清单；成功时通常为空 |
| `status` | `"ok" \| "needs_human" \| "failed"` | 节点状态：`needs_human` = 有冲突需人工；`failed` = 输入/解析/校验失败 |
| `started_at` | `str` | 开始时间（ISO8601，本地时区） |
| `finished_at` | `str` | 结束时间（ISO8601） |
| `duration_seconds` | `float` | 总耗时（秒） |
| `agent` | `dict` | CLI 路径下由 `settings_summary(settings)` 写入的模型/profile 信息；库调用默认 `{}` |
| `datasheet_path` | `str` | `datasheet.json` 落盘路径（仅成功/needs_human 时有） |

---

## 三、`Node2State`（LangGraph state）字段说明

定义于 `node2_extract.py` 的 `Node2State(TypedDict, total=False)`，所有字段均可选。
接口约定：**输入**用 `lcsc` / `requirement` / `work_dir` / `prepare_dir`（+ 可选 `datasheet` 作为 meta 回退）；
**输出**是 `extract()` 返回的 state 增量，包含 `datasheet_spec` / `extraction_report` / `status` / `error`。

### 3.1 输入字段

| 字段 | 类型 | 默认 | 含义 |
| --- | --- | --- | --- |
| `lcsc` | `str` | — | LCSC 编号；用 `normalize_lcsc` 归一化，非法则 `status="failed"` |
| `requirement` | `str` | `""` | 需求原文；为空时回退读 `work/node1/<LCSC>/requirement.json` 的 `requirement` 字段 |
| `work_dir` | `str` | `"work/node1"` | 节点 1 产物根目录；实际使用 `<work_dir>/<LCSC>/` |
| `prepare_dir` | `str` | `"work/node2"` | PDF 拆解材料根目录；实际使用 `<prepare_dir>/<LCSC>/` |
| `datasheet` | `dict` | — | 节点 1 的 PDF 元数据回退：当 `meta.json` 不存在时直接当作 meta（需含 `path`/`sha256`/`bytes`/`pdf_url`） |

### 3.2 输出字段（`extract()` 返回的增量）

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `datasheet_spec` | `dict` | 通过校验的 `datasheet.json` 内容；失败时为 `{}`。命名刻意避开节点 1 的 `datasheet`（PDF 元数据） |
| `extraction_report` | `dict` | 抽取报告（结构见第二节） |
| `status` | `"ok" \| "needs_human" \| "failed"` | 节点结果：`ok` 可进节点 3；`needs_human` 硬停举手指待人工；`failed` 输入/PDF/解析/校验失败 |
| `error` | `str` | 失败或冲突摘要：`failed` 为首条错误；`needs_human` 为最多 3 条冲突的 `kind: detail` 拼接（超出附“另有 N 条冲突”）；`ok` 为 `""` |

### 3.3 返回值对应的三种路径

| 情况 | `status` | `datasheet_spec` | 是否写 `datasheet.json` | 是否写 `extraction_report.json` |
| --- | --- | --- | --- | --- |
| 输入/PDF 校验失败 | `failed` | 未返回 | 否 | 输入阶段失败不覆盖旧报告；`prepare_pdf` 失败也不写报告 |
| agent 输出重试后仍不可用/校验失败 | `failed` | `{}` | 否 | 是 |
| 校验通过且无冲突 | `ok` | 结构化结果 | 是 | 是 |
| 校验通过但有冲突（需求/引脚/agent 自报） | `needs_human` | 结构化结果 | 是 | 是 |

### 3.4 输入产物依赖（节点 1）

`_resolve_inputs` 读取并校验：

- `work/node1/<LCSC>/meta.json`（或 state 的 `datasheet`）：字段 `path`（PDF 路径，默认 `datasheet.pdf`）、`sha256`、`bytes`、`pdf_url`。
- `datasheet.pdf` 存在、文件头为 `%PDF-`、`sha256` 与 `meta.json` 一致、字节数与 `bytes` 一致（有该字段时）。
- `requirement`：state 优先，否则读 `work/node1/<LCSC>/requirement.json`。
