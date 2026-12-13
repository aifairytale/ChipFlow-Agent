# 芯流 ChipFlow 开发计划（DCDC 原理图线）

> 整理日期：2026-12-13
>
> 范围：DCDC 电源设计线，从器件需求到 `.eprj3` 原理图与截图；当前不绘制 PCB。
>
> 依据：参考 `C:\Users\Administrator\Desktop\ChipFlow Agent` 中的 easyeda-eprj3-skill、easyeda-format-skill、easyeda-cli-skill-main、easyeda-api-skill；仓库 `README.md` 与 `docs/node2-datasheet-extraction.md`、`docs/node3-recipe-selection.md`、`docs/node4-component-selection.md`、`docs/原理图门禁清单.md` 作为节点实现记录。
>
> 说明：本文采用 6 节点划分，以本文档为准。

---

## 0. 一页摘要

- **工作流构想**：一句话描述 DCDC 需求 → 可编辑、可回退的 `.eprj3` 原理图工程 + 原理图截图。
- **控制方式**：LangGraph 状态机 + 「古法编程」；节点、边、门禁全部显式建模，模型只在节点内部做判断，不自由调度整条链路。
- **状态真相源**：`.eprj3` 工程目录 + Git 快照；回退粒度 = 一个设计动作。
- **工作流**：6 个节点——需求获取与手册下载 → 手册结构化抽取 → 器件标准化 / 参数化 / recipe 编写 → 原理图几何绘制 → `build.js` 构建与评分 → 截图 + 人审核。
- **当前进度**：节点 1、2 已交付；节点 3 进行中；节点 4–6 未开始。详见第 5 节。

---

## 1. 项目定位与范围

芯流 ChipFlow 是面向**中小硬件团队、超级个体、硬件全栈**的端到端人机协同设计 Agent。

**不做「许愿式 Agent」**：不承诺「一句话一键生成」，而是承诺三件可验证的事：

1. **关键决策由人掌握**——最后一道人审的签字权在人手里；
2. **重复劳动由 AI 承担**——查手册、算参数、画原理图、跑构建；
3. **任何一步出错都能回退**——借助 `.eprj3` 工程快照退回上一个设计动作，并从那里接着跑。

**当前范围**

- 只做 DCDC 原理图线，输出 `.eprj3` 原理图与截图；
- 当前不绘制 PCB，PCB 相关计划不在本文范围内；
- 多方案并行暂不做，先跑通单方案闭环。

---

## 2. 总体架构

| 层 | 职责 | 关键点 |
| --- | --- | --- |
| 交互层 | 让人看得见、改得动 | 嘉立创 EDA 插件 / Web UI；产物始终可手工接管 |
| 编排层 | 管住长流程 | 确定性节点 + 显式门禁，禁用模型自由调度 |
| 能力层 | 把设计动作变成可调用工具 | 每个工具对应一个节点，输入输出有契约 |
| 状态层 | 记录「现在在哪、能退回哪」 | `.eprj3` 目录 Git 快照，回退粒度 = 一个设计动作 |
| 知识层 | 承载方法论 | 经验写成判据、检查项与阈值，而不是散落的提示词 |

**状态与回退**

- 状态即文件：不存在「Agent 记忆里的状态」与「工程实际状态」不一致的问题；
- 回退即 checkout：退到一个快照，就是退到一个真实可打开的工程；
- 分叉即分支：想试另一套方案就开分支，不行就丢弃；
- 可审计：谁在哪个设计动作改了什么，diff 里一清二楚。

---

## 3. 工作流：6 个节点

每个节点是**一次可验证的设计动作**；每条边是**一次显式门禁或条件分支**；产物始终是**可编辑工程**。节点 4 → 5 构成「绘制 → 构建 → 评分 → 重画」的收敛环。

### 3.1 节点总览

| 节点 | 名称 | 输入 → 输出 | 是否用 Agent | 状态 |
| --- | --- | --- | --- | --- |
| 1 | 需求获取 + 数据手册下载 | 需求 / LCSC → `datasheet.pdf`、`requirement.json`、`meta.json` | 否（脚本） | 已交付 |
| 2 | 数据手册结构化抽取 | PDF → `datasheet.json`、`extraction_report.json` | 是 | 已交付 |
| 3 | 器件标准化 → 参数化 → recipe 编写 | `datasheet.json` + 需求 → `design.json`（无几何）、`bom.csv`、recipe | 是 | 进行中 |
| 4 | Agent 绘制原理图走线（几何绘制） | `design.json` + recipe + 手册 → `design.json`（含 `sch` 几何） | 是 | 未开始 |
| 5 | `build.js` 构建工程 | `design.json`（含几何）→ `.eprj3`、`build_report.json` | 否（脚本） | 未开始 |
| 6 | 截图 + 人审核 | `.eprj3` + 构建报告 → 原理图截图、审核结论（通过 / 回退） | 脚本 + 人（Agent 判断回退） | 未开始 |

### 3.2 节点 1：需求获取 + 数据手册下载（已交付）

- **职责**：解析 LCSC 编号；经 EasyEDA 公开器件接口 → 立创手册页 → 主 PDF 链接筛选；下载并用 `%PDF-` 校验，sha256 缓存。
- **失败语义**：没给 LCSC 编号时用 `interrupt()` 追问，最多 3 次；网络错误重试 1 次；仍失败提示用户并硬退出。
- **产出**：`datasheet.pdf`、`requirement.json`、`meta.json`。

### 3.3 节点 2：数据手册结构化抽取（已交付）

- **预处理**：PyMuPDF 生成 `text/`、`pages/`、`images/`、`manifest.json`；只处理有文本层的电子版 PDF，不做 OCR。
- **运行时**：DSH `node2` profile，只读文本 + 读图 + `read-only` sandbox，关闭 shell / 写文件 / 网络；模型默认只使用 `dsh flash`（可读图）。
- **抽取与校验**：Agent 输出 `datasheet.json` + `extraction_report.json`；pydantic schema 校验，`eda.js pins` 比对引脚数。
- **图像处理**：尽量提取；提取不到降级为文字描述 + 页码，不虚构图形内容。
- **失败语义**：`conflicts[]` 非空或 `status=needs_human` 即硬停「举手」；校验失败带错误重试 1 次；`missing[]` 作为已知缺口传入节点 3，不阻塞选型。

### 3.4 节点 3：器件标准化 → 参数化 → recipe 编写（进行中）

由原节点 3（recipe 选型 + 参数化）与原节点 4（器件标准化选型）合并而来，内部按三步执行。

**① 器件标准化**

- 主 IC 的 LCSC 由节点 2/3 锁定，本节点不换型；被动件只允许改 `lcsc` / `ic` / 封装，取值以参数化结果为准，不凭经验改值。
- 数据来源：JLC SMT 选型接口 + LCSC 产品详情 + `eda.js search --lcsc` 官方库器件名；脚本预生成 `component_catalog.json` 候选短名单，Agent 只从候选里选，避免凭记忆编料号。
- 选型优先级：同等条件优先立创基础库，扩展库必须有明确理由；主 IC 与分立式器件都必须有库存且可 SMT 贴片，无库存 / 不可 SMT 的候选直接排除；库存 / 价格为查询时快照，采购前人工复核。
- 所有器件最终必须有 LCSC 编号；任一器件没有可采购料号、没有库存或不可 SMT 贴片 → `needs_human`，不进入节点 4。
- 产出：标准化选型表（`lcsc` / `ic` / 封装 / 替代料）与封装变更记录，生成 `bom.csv`；选型结果由 ③ 写入 `design.json`。

**② 参数化**

- 按手册公式与需求计算分压 / 限流 / 定时 / 电感 / 电容等取值。
- 器件值只能来自手册或 recipe 默认值，不套「常见值」；`vout.formula` / `vref` 缺失时写入 `unresolved[]` 硬停。
- 降额硬规则：电容耐压 ≥ 2× 工作电压；电感饱和电流 ≥ 1.3× 峰值电流；电阻功率 ≥ 2× 实际功耗；二极管耐压 / 电流 ≥ 1.5× 最坏值。
- 候选属性缺耐压 / 饱和电流时，宁可 `unresolved` 也不按经验值填。

**③ recipe 编写**

- 匹配 20 个 recipe 模板（无匹配则自写），把标准化器件与参数化结果合并，生成 recipe 与只含电路定义的 `design.json`；后者不得出现 `sch` / `pcb` / `board` 几何字段。
- 连通性校验：每个非 NC 网络至少 2 个引脚；手册明确连接的引脚必须有外围器件。
- **失败语义**：`unresolved[]` 非空、器件无 LCSC、连通性不过 → 硬停「举手」，不进入节点 4。

### 3.5 节点 4：Agent 绘制原理图走线（几何绘制，未开始）

- **输入**：`design.json`（无几何）、recipe、手册引脚图 / 典型应用电路、`docs/原理图门禁清单.md`。
- **职责**：用 DSH + easyeda-eprj3-skill 的原理图能力，把几何显式写入 `design.json`——按功能与信号流分块，电源 / 地方向统一，按真实脚位、极性与参考电路放置和连线；当前不做跨页（DCDC 原理图一页即可画完）；NC 不连线。
- **约束**：只用声明式几何，禁止增量式改 `.eprj3`；`sch` 字段、分块框与端口按 easyeda-eprj3-skill 的 `design.json` 几何契约表达；坐标以 `build.js --geometry` 读到的实际符号引脚为准；只写 `sch` 几何。
- **自检**：`build.js --geometry` + 网表逐脚比对；断线、单脚网络、引脚悬空先自行修复，再交给节点 5。
- **产出**：含 `sch` 几何的 `design.json` 与原理图记录。

### 3.6 节点 5：`build.js` 构建工程（未开始）

- **定位**：脚本节点，不使用 Agent；对节点 4 输出的 `design.json` 运行 `build.js`，把几何落盘为 `.eprj3`，再跑 `validate` / ERC / intent / lint-layout 四组门禁。
- **产出**：`build_report.json`（评分 + findings + 重画建议）。评分规则 `score = max(0, 100 − Σ 权重)`，ERC / intent / lint 的 error 必须为 0；截图不在本节点生成，由节点 6 的脚本完成。
- **失败回流**：出现 error 或分数低于阈值 → 带报告与建议回节点 4 重绘；同一设计最多 5 次迭代——前三次按 100 分收敛，第四次起 lint 降级到 70 分（ERC / intent / validate 仍必须 0 error），第五次仍不达标 → 举手交人。不做半自动修复：节点 5 只产出 findings 与重画建议，重画统一由节点 4 完成。
- **留档**：每次构建重新生成并留档；用新的 build 报告与截图文件名，旧结果不得当作本次证据。

### 3.7 节点 6：截图 + 人审核（未开始）

- **定位**：脚本截图 + 人审核。脚本先对 `.eprj3` 生成原理图截图；人再对照截图、`.eprj3`、`build_report.json` 与原始手册审核。
- **审核内容**：电源树、反馈分压、补偿网络、去耦、极性、上电时序、封装与料号可采购性等门禁覆盖不到的部分。
- **回退判定**：人输入修改意见，由 Agent 判断回退目标——选型问题回节点 3 重新选型，几何 / 走线问题回节点 4 重画，构建问题回节点 5 重跑。
- **通过**：签字放行，工作流结束，交付最终 `.eprj3` 原理图 + 截图。
- **人审只在最后**；中间节点靠门禁与硬判据，不设人工签字。

### 3.8 节点边界规则

- 全流程只走声明式 `design.json`；节点 3 的 `design.json` 出现 `sch` / `pcb` / `board` 几何即判失败。
- 节点 4 只写 `sch` 几何；当前不涉及 PCB。
- 主 IC 不换型；所有器件必须有 LCSC；`unresolved[]` 非空 → 硬停「举手」，不带着没把握的参数继续画图。

---

## 4. 已定口径（决策）

| # | 决策 | 口径 |
| --- | --- | --- |
| D1 | 控制方式 | LangGraph 状态机 + 古法编程；节点 / 边 / 门禁显式建模，禁止模型自由调度整条链路 |
| D2 | 状态真相源 | `.eprj3` 工程目录 + Git 快照；回退粒度 = 一个设计动作 |
| D3 | 产物形态 | 始终是可编辑 `.eprj3`；全流程只走声明式 `design.json`，几何由节点 4 一次写入 |
| D4 | 人审位置 | 人审只在最后（节点 6）；中间节点用门禁与硬判据保证质量，不设人工签字 |
| D5 | 方案数量 | 暂不做多方案并行，先跑通单方案闭环 |
| R1 | 失败语义 | 宁可「举手」硬停，不猜、不编造参数；`conflicts[]` / `unresolved[]` 非空即硬停 |
| R2 | 重试 | 网络错误重试 1 次；校验失败带错误清单重试 1 次；仍失败中止 |
| R3 | 构建收敛 | 门禁 error 恒为 0；同一设计最多 5 次迭代：前三次按 100 分收敛，第四次起 lint 放宽到 70 分（ERC / intent / validate 仍必须 0 error），第五次仍不达标则举手交人；不做半自动修复，重画由节点 4 完成 |
| R4 | 重建与留档 | 每次构建都重新生成并留档；用新的 build 报告 / 截图文件名，旧结果不得当作本次证据 |
| S1 | PDF 范围 | 只处理有文本层的电子版 PDF；不做 OCR，不处理扫描件与手写件 |
| S2 | 图像处理 | 图尽量提取；提取不到降级为文字描述 + 页码，不虚构图形内容 |
| S3 | recipe 缺失 | 没有匹配 recipe 时自写 recipe / `design.json`；器件值仍必须来自手册或 recipe 默认值 |
| S4 | 器件编号 | 所有器件最终都要有 LCSC 编号；主 IC 由节点 2/3 锁定，节点 3 不换型 |
| S5 | 选型优先级 | 同等条件下优先立创基础库；主 IC 与分立式器件必须有库存、可 SMT 贴片；扩展库必须有明确理由；库存 / 价格为查询时快照，采购前人工复核 |
| S6 | BOM | 生产模式把器件切成系统库 `ic` + `lcsc`；离线模式必须标注 BOM 不可直接采购，不能声称可直接采购 |

---

## 5. 当前进度

### 5.1 已完成

**工程骨架与示例**

- LangGraph 开发环境、Hello World 图、ReAct Agent 示例、联网检索示例均已落地；
- 已注册 `hello` / `agent` / `research` / `node1` / `node2` / `node3` 六张图；
- 依赖由 `pyproject.toml` + `uv.lock` 锁定（Python 3.11+）。

**节点 1：需求获取 + 数据手册下载**

- 已交付；27 项离线测试通过；
- 实测 `C42376977` 下载成功（11 页），缓存命中复跑不联网。

**节点 2：数据手册结构化抽取**

- 已交付；
- 实测 `C7210174`（MP2338）：`status=ok`，attempts=1，约 35 s；
- 实测 `C15051`（MP1584）：3 条真实冲突 → `needs_human`，验证硬停；
- 实测 `C84817`（MT3608）：第 1 次 schema 不过，带错误重试后通过，但因手册缺连续输出电流保证 → 硬停。

### 5.2 进行中

**节点 3：器件标准化 → 参数化 → recipe 编写**

- 三步已合并落地：
  - `recipe_prepare.py`：生成 20 个 recipe 的目录；
  - `component_catalog.py`：JLC SMT / LCSC 查询、7 天缓存、库存 / 可 SMT / 封装过滤、
    降额（电容耐压、电感 Isat、电阻功率、二极管耐压电流）、评分与候选短名单；
  - `component_select.py`：选型提示词、`bom_plan` 校验、design 应用、官方库器件名
    回退、`bom.csv` / `selection_report.json` / `recipe.json`；
  - `node3_recipe.py`：节点主体、recipe 提示词、计划校验、recipe 合并、主 IC 绑定、
    连通性校验、两次只读 agent 编排、CLI；
  - `tests/test_node3.py` + `tests/test_component_catalog.py` +
    `tests/test_component_select.py`：离线测试覆盖 recipe / 候选 / 选型 / 应用。
- 实测 `C7210174`（干净节点 2 产物为输入）：
  - 冷启动：总耗时 106.47 s（候选目录 36.41 s + recipe agent 19.94 s +
    选型 agent 34.38 s + `eda.js pins --batch` 15.62 s）；
  - 热缓存：总耗时 51.89 s；策略 `custom`，14 个 part，
    `parts_with_lcsc=14`、`official_name_count=14`、`mode=production`、
    `bom_purchasable=true`，无 `unresolved`；recipe / 选型 agent 均 1 次通过；
  - `design.json` 无 `sch`/`pcb`/`board`；主 IC 仍为 `C7210174`；
  - 封装变更：`C1/C5/C6 0603→0805`、`L1 0603→SMD,6X6MM`，均写入
    `bom.csv` 与 `selection_report.json`。
- 节点 3 不再跑 `build.js --geometry`（构建与几何由节点 4/5 负责）；连通性校验保留。
- 原节点 4（器件标准化）已合并入本节点，`docs/node4-component-selection.md`
  保留为数据来源 / 选型规则 / 降额表参考；节点 3 文档已按合并后口径重写。

### 5.3 未开始

- 节点 4：Agent 绘制原理图走线（几何绘制）；
- 节点 5：`build.js` 构建工程；
- 节点 6：截图 + 人审核。

---

## 6. 风险与外部依赖

### 6.1 技术风险

1. **recipe 覆盖不足**：20 个 recipe 里只有 `buck-5v` 一条 buck 主电路，输入 / 输出范围窄；不匹配时走 `custom` 并自写 recipe（决策 S3），对模型判断依赖更高。
2. **引脚映射**：`buck-5v` 的 U1 是 6 脚模板，真实器件常见 8 脚；节点 3 必须用 `datasheet.pins` 覆盖模板引脚，`build.js --geometry` 是最后防线。
3. **参数公式依赖节点 2**：若 `vout.formula` / `vref` 缺失，节点 3 不能算反馈分压，必须写进 `unresolved[]` 硬停，不能套「常见值」。
4. **非 `ic` 器件丢 LCSC**：skill 当前对非 `ic` 器件会丢弃 `lcsc`，BOM 的立创编号列为空；生产模式必须全部切系统库 `ic` + `lcsc`，离线模式需明确标注 BOM 不可直接采购。
5. **接口稳定性 / 时效**：JLC / LCSC 是内部接口，可能变化；库存、价格与 SMT 状态只是查询时快照，采购前需人工复核。
6. **主 IC 断货或停贴**：节点 3 不允许换主 IC；断货 / 停贴时 `needs_human`，由人决定是否带新 LCSC 从节点 1 重跑。
7. **降额数据不足**：候选属性缺耐压 / 饱和电流时，宁可 `unresolved` 也不按经验值填。

### 6.2 外部依赖

- 嘉立创 EDA 客户端（`eda.js` 引脚比对、官方库器件名、截图与客户端复核）；
- 模型凭据（默认 `dsh flash`，可读图）（节点 2）；
- JLC SMT 选型接口、LCSC 产品详情接口（节点 3）；
- 网络可用性（重试 1 次后按失败处理）。

---

## 7. 里程碑与验收

### 7.1 里程碑

| 阶段 | 内容 | 状态 |
| --- | --- | --- |
| M0 | 环境、骨架、README、方法论 | 已完成 |
| M1 | 节点 1–2：下载手册 → 结构化抽取 | 已交付 |
| M2 | 节点 3：器件标准化 → 参数化 → recipe 编写 | 进行中 |
| M3 | 节点 4–5：几何绘制 → `build.js` 构建、门禁与评分 | 未开始 |
| M4 | 节点 6：截图 + 人审核 + DCDC 原理图线真实器件闭环 | 未开始 |

### 7.2 验收

| 验收项 | 标准 |
| --- | --- |
| 确定性编排 | 同一输入可复现同一节点序列 |
| 人审门 | 节点 6 未签字则流程不算完成 |
| 可回退 | 任一节点可退到上一步 `.eprj3` 快照并续跑 |
| 产物可用 | `.eprj3` 可在嘉立创 EDA 中正常打开编辑 |
| 门禁 | `validate` / ERC / intent 的 error 为 0；lint 按 R3 收敛 |
| 交付物 | DCDC 原理图 `.eprj3` + 原理图截图 |

---

## 8. 参考文档

- `README.md`：项目定位、架构、方法论与演示示例（工作流以本文档为准）；
- `docs/node2-datasheet-extraction.md`：节点 2 提示词、实现方案、验收规则与实测；
- `docs/node3-recipe-selection.md`：recipe 选型 + 参数化的提示词、实现方案、dsh profile 与实测；
- `docs/node4-component-selection.md`：器件标准化（原节点 4）的开发 plan、数据来源、选型规则与估时；
- `docs/原理图门禁清单.md`：ERC / intent / lint / validate 四组门禁与 DCDC 易错项；
- `docs/eprj3-四个skill工作流.md`：`.eprj3` 与 EDA skill 的阶段工作流、门禁与失败模式；
- `docs/langgraph-quickstart.md`、`docs/langgraph-agent-tutorial.md`、`docs/langgraph-web-search.md`：LangGraph 环境与示例。
