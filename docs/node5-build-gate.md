# 节点 5：`build.js` 构建门禁（纯脚本）

> 上游：节点 4 产出的 `work/node4/<LCSC>/design.json`（**必须含 `sch` 几何**）。
> 下游：节点 6 读取本节点的构建报告，对 `.eprj3` 截图并交人审核。
> 依据：`docs/ChipFlow-开发计划.md` 3.6、R3、R4。

节点 5 不使用 Agent。它只做一件事：把节点 4 的声明式几何交给 `build.js` 落盘成
`.eprj3`，读取四组门禁的结果，判断「通过 / 回节点 4 重画 / 举手交人」。

---

## 1. 定位

| 项 | 内容 |
| --- | --- |
| 节点名 | `build_gate` |
| 是否需 Agent | 否（纯脚本） |
| 输入 | `design.json`（含 `sch` 几何）、`easyeda-eprj3-skill` |
| 输出 | `attempt_<n>/<name>.eprj3`、`build_attempt_<n>.json` |
| 落盘位置 | `work/node5/<LCSC>/` |
| 不做 | 不摆器件、不连线、不改 `design.json`、不半自动修复、不截图 |

**为什么不让 Agent 做**：`build.js` 的输入是已经确定的几何；构建命令、门禁判定和
评分都是确定性的。让模型参与只会引入不可复现的差异。重画是节点 4 的职责，节点 5
只把 findings 原样带回去。

---

## 2. 输入契约

节点 4 的 `design.json` 必须满足：

- 顶层有 `sch` 对象，且 `sch.place` 是对象；
- `sch.wires` / `sch.flags` / `sch.ports` 按 easyeda-eprj3-skill 的
  `docs/ai-layout.md` 几何契约编写；
- 不要求 `pcb`（节点 5 固定用 `--schematic-only` 构建）；
- 器件可以用系统库 `ic`（需要 EasyEDA 客户端）或预设 `symbol` / `footprint`。

如果 `design.json` 没有 `sch`，节点 5 直接判 `failed`，不消耗构建次数——因为这是
「节点 4 还没画」而不是「画得不好」。

---

## 3. 执行流程

```text
node5_build.build(state):
  1. 解析 LCSC、design.json 路径、输出目录
  2. 校验 design.json 存在且含 sch
  3. attempt = 已有 build_attempt_*.json 的最大编号 + 1（最多 2 次：首次 + 重试 1 次）
  4. 新建 attempt_<n>/，把 design.json 快照复制进去
  5. 跑 build.js：
       node scripts/build.js --design attempt_<n>/design.json \
            --dir attempt_<n> --schematic-only --force \
            --report build_attempt_<n>.json
  6. 从 --report 解析 validate / erc / intent / lint（+ 客户端 schDrc / audit）
  7. 按 R3 判定 status：ok / redraw / needs_human / failed
  8. 写 build_attempt_<n>.json（含原始报告、findings、重画建议、命令与耗时）
```

> `--report` 在 `build.js` 判定失败之前写入，所以即使 ERC / lint 不过，节点 5 仍然
> 拿得到完整报告；只有 `validateDesign` 在写盘前失败（退出码 2）才没有报告。

---

## 4. 门禁与评分（R3）

四组门禁由 `build.js` 一次跑完：

| 门禁 | 失败条件 | 是否可放行 |
| --- | --- | --- |
| `validate` | 任何格式 error | 否 |
| `ERC` | 任何 error | 否（节点 5 不传 `--allow-erc`） |
| `intent` | 任何 error（仅当 design 声明了 `expect` / 极性 / roles） | 否 |
| `lint-layout` | error > 0 或 **score < 阈值** | 否 |

另外两项也按失败处理：

- `audit`：生成工程与声明电路不一致（`ok=false`），没有放行开关；
- `schDrc`：客户端原理图 DRC 的 fatal/error（有系统库器件时才有）。

评分直接取 `build.js` 报告里的 `lint.score`：

```text
score = max(0, 100 − Σ 每条 finding 的 weight)
```

阈值按尝试次数：

| 尝试 | lint 阈值 | validate / ERC / intent / lint 的 error |
| --- | --- | --- |
| 第 1 次 | 100 | 必须 0 |
| 第 2 次（唯一一次重试） | 不要求（0） | 仍必须 0 |

只允许重试一次：第 1 次失败带 findings 回节点 4 重画；第 2 次不论 lint 分数
多少，只要没有 error 且 audit 通过即 `ok`；第 2 次仍有 error → `status=needs_human`，
举手交人。节点 5 不做任何半自动修复，也不自己改设计；重画统一回节点 4。

---

## 5. 输出

`work/node5/<LCSC>/`：

```text
build_attempt_1.json        # 本次构建的汇总报告（节点 6 / 人审的证据）
build_raw_attempt_1.json    # build.js --report 的原样报告
build_attempt_2.json
attempt_1/
  design.json               # 本次构建使用的设计快照
  <name>.eprj3              # build.js 生成的工程（可编辑）
  sch/ pcb/ ...             # build.js 自己管理
build_exhausted.json        # 超过 2 次时的举手记录（可选）
```

`build_attempt_<n>.json` 的关键字段：

| 字段 | 内容 |
| --- | --- |
| `attempt` / `max_attempts` | 第几次 / 上限 2（首次 + 重试 1 次） |
| `status` | `ok` / `redraw` / `needs_human` |
| `score` / `threshold` | lint 分数与本次阈值 |
| `gates` | 四组门禁的 errors / warnings / score / ok |
| `findings` | 统一后的 `{gate, code, level, message, fix, ref, net}` |
| `redraw_suggestions` | 给节点 4 的重画建议（来自门禁的 `fix`，不自行发挥） |
| `design_path` / `eprj3` / `project_dir` | 本次产物路径 |
| `build_report_path` | 原始 `build.js` 报告路径（`build_raw_attempt_<n>.json`） |
| `aggregated_report_path` | 本节点汇总报告路径（`build_attempt_<n>.json`） |
| `raw_build_report` | 原始报告全文（便于审计） |
| `build.returncode` / `stdout_tail` / `stderr_tail` | 命令结果 |

**图面文字**：构建完成后节点 5 统一修补 `.esch2` 属性——器件 `Name` 改为器件 `value`
（没有值则隐藏），隐藏 `Value` 重复文本；电源符号/端口名称隐藏；导线的 `NET`
属性保留网名（电气连接不变），用白色与隐藏可见性使网络名不在图面显示。

**R4 留档**：每次构建都新建 `attempt_<n>/` 与 `build_attempt_<n>.json`，不用旧报告
或旧截图冒充本次证据。`--force` 只清理 `attempt_<n>/` 里 skill 自有的 `sch/`、`pcb/`、
`panel/`、`.tmp/`，不会碰 `design.json`。

---

## 6. 失败语义

| 情况 | status | 处理 |
| --- | --- | --- |
| 四组门禁全过且分数 ≥ 阈值（第 2 次只要求无 error） | `ok` | 进入节点 6 |
| 有 error / 第 1 次分数不足，attempt < 2 | `redraw` | 带 `findings` / `redraw_suggestions` 回节点 4 |
| 第 2 次仍有 error | `needs_human` | 举手交人，附构建报告 |
| 已有 2 次构建记录 | `needs_human` | 写 `build_exhausted.json`，不再构建 |
| design 缺失 / 没有 `sch` | `failed` | 先跑节点 4；不消耗次数 |
| `build.js` / node / skill 缺失、超时（>600 s） | `failed` | 环境问题，修好后重跑 |

`build.js` 退出码 2（`validateDesign` 失败）会在第 1 次归为 `redraw`（设计结构
本身需要节点 4 修正），第 2 次归为 `needs_human`，并写一份最小报告消耗本次尝试，
避免原地循环。其他无法执行的情况才是 `failed`。

---

## 7. CLI

```powershell
# 默认读 work/node4/<LCSC>/design.json，输出到 work/node5/<LCSC>/
uv run chipflow-node5 --lcsc C42376977

# 指定节点 4 的 design.json / 输出目录
uv run chipflow-node5 --lcsc C42376977 --design path\to\design.json --out-dir work\node5
```

退出码：

| 退出码 | 含义 |
| --- | --- |
| `0` | 构建通过（`status=ok`） |
| `3` | 回节点 4 重画（`status=redraw`） |
| `2` | 举手交人（`status=needs_human`） |
| `1` | 环境 / 输入失败（`status=failed`） |

---

## 8. dsh profile

节点 5 **不需要** profile，也不调用模型。

---

## 9. 测试

```powershell
uv run pytest tests/test_node5.py -q
```

覆盖：

- 阈值：第 1 次 100 分；第 2 次不再要求 lint 分数，只要求没有 error；error 始终拦截；
- findings / 重画建议提取；
- 尝试次数自动递增、超过 2 次的举手、第二次仍有 error 时举手；
- `design.json` 缺失 / 没有 `sch` 时不消耗次数；
- 一个真实 `build.js` 集成用例：用最小原理图（J1/R1/D1）构建，断言 `ok`、
  score=100、`.eprj3` 存在。

真实 DCDC 用例（`work/node4/C42376977/design.json`，11 个器件、53 段导线、
系统库 IC）实测：

| 阶段 | 结果 |
| --- | --- |
| 构建 | `build.js --schematic-only` 一次通过 |
| validate | 0 error / 0 warning |
| ERC | 0 error |
| lint | 100/100 |
| 客户端 schDrc | 0 fatal / 0 error / 0 warn |
| 产物 | `attempt_1/C42376977_5V_BUCK.eprj3` |

> 该设计由节点 4 的几何契约生成，用于验证节点 5；节点 4 本身尚未实现。
