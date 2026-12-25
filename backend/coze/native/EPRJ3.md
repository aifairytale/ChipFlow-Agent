# EasyEDA EPRJ3 工具插件

在 Coze Studio 0.5.1 的「探索 → 工具插件 → 本地插件」中找到 `EasyEDA EPRJ3`。这个内置插件的 ID 为 `987`，包含 54 个工具，分为六类。它与 [EasyEDA CLI](EASYEDA_CLI.md)（`986`）可以分别添加到同一个节点。工作流保存每项工具的 ID 和参数设置，类别与折叠状态只用于界面。

## 在节点里添加工具

1. 在大模型节点或外部 Agent 节点的「工具」栏点「＋」，选择「探索工具」，搜索并展开「EasyEDA EPRJ3」。
2. 点「全部添加」选中所有工具，或点「添加本类」选中一类。也可展开类别，单独添加。重复添加会保留已选项和原有参数设置。
3. 展开插件后可用中文名称、调用名、类别或功能说明搜索。搜索时批量按钮只增删匹配项。输入完整工具名可以精确定位，例如 `pcb_drc`。
4. 在已绑定列表依次展开「EasyEDA EPRJ3」和类别，编辑单项参数。插件、类别和单项旁的垃圾桶分别移除相应范围的绑定。折叠不会禁用工具。

| 业务组 | 数量 | 用途 |
| --- | ---: | --- |
| 需求与电路设计 | 10 | 明确需求、选择模板、检查设计意图、生成修复副本 |
| 工程与元件库 | 12 | 建工程、构建、维护符号与封装、导出交付副本 |
| 原理图编辑 | 8 | 放置元件、查询引脚、接线、标注、调整位号 |
| PCB 编辑 | 4 | 放置封装、绘图、丝印、禁布区 |
| 工程检查与审计 | 12 | 结构校验、ERC、DRC、三维碰撞、网表、布局、报告与文件读取 |
| 客户端操作 | 8 | 客户端诊断、系统库检索、网表导出、截图、铺铜、布线 |

大模型需要支持工具调用。外部 Agent 沿用节点的工具权限和调用次数上限。一次绑定一个组不会执行该组的工具。仅在要使用客户端自动布线或铺铜时选择对应工具。

## 首次启用

- 后端、Web 补丁、Windows 执行器和 [运行策略](runtime/easyeda-policy.json) 要来自同一版本。用 [build.sh](build.sh) 构建干净的 Coze Studio 0.5.1 源码，按现有流程用 [activate.py](activate.py) 启用。更换策略或执行器后，在当前任务结束时重启本机运行服务。
- 按 [本机运行说明](runtime/README.md) 准备环境。在工作流所属账号和空间导入已获授权的 `easyeda-eprj3-skill.zip`，勾选「允许 Windows 本机运行」并保存。已导入并授权的资源可复用，无需再往节点里绑定 Skills。受支持的版本为 2.2.13，执行器按完整 ZIP 摘要放行。
- 客户端组和 `pcb_collision` 需要配置本机嘉立创 EDA 专业版或 EasyEDA Pro。涉及系统库的构建也可能需要客户端。先用 `client_status` 诊断。
- 插件注册、前端目录、参数类型和脚本入口共用 [工具目录](runtime/eprj3_catalog.py)。每项工具 ID 固定，范围为 `9870001` 至 `9870054`。添加工具时保留已有编号。

## 用工程快照连续调用

可先给节点添加「工程与元件库」「原理图编辑」「工程检查与审计」。以下示例只验证工程结构，未完成连线。

| 调用 | 参数 | 下一步 |
| --- | --- | --- |
| `project_init` | `{"name":"demo"}` | 取返回的 `project` 为 A |
| `sch_place` | `{"project":"A","sch":"Schematic1","sheet":"P1","symbol":"RES","footprint":"R0603","refdes":"R1","x":300,"y":300}` | 取新 `project` 为 B |
| `sch_pin_points` | `{"project":"B","sch":"Schematic1","sheet":"P1"}` | 用返回的实际引脚坐标接线 |
| `project_validate` | `{"project":"B"}` | 检查索引、文档和引用 |
| `project_finalize` | `{"project":"B"}` | 清理交付副本中的临时库，下载 `project.zip`，保留 B 供后续编辑 |

A 和 B 需替换成工具返回的 32 位快照 ID。编辑工具在副本上工作。只读检查通常沿用输入的 `project`。可把同一个 ID 传入不同编辑分支。原理图和 PCB 的坐标刻度不同，原理图使用图页单位，PCB 使用 mil。

外部 Agent 在现有工具协议里可以返回 `{"coze_tool":"project_init","arguments":{"name":"demo"}}`。后端只向节点提供已绑定的工具。大模型节点直接使用 Coze 的函数调用。

## 读取结果和报告

- `ok` 与 `status` 表示业务结果。`ok` 表示本次操作通过，`needs_input` 需补充需求，`changes_available` 有修复建议，`failed_check` 需处理检查项，`error` 表示执行失败。先读 `message` 和 `result`，再决定下一步。
- `design`、`geometry`、`report` 接受工具返回的引用，也可传 JSON 对象序列化后的字符串。电路模板提供电路信息，构建 PCB 时仍需明确布局布线。
- `run` 是运行记录 ID。`files` 是 JSON 字符串，包含文件名、大小和需当前用户登录的下载链接。`board_pipeline` 可同时返回工程、构建摘要、网表审计和 Markdown 报告。
- 读取长结果时用 `artifact_read`，例如 `{"run":"上一步的运行 ID","file":"audit.json","offset":0}`。后续把 `next` 填入 `offset`，直到 `next` 为 0。每段最多 8192 字节，按 UTF-8 字符边界切分。仅支持本插件输出的指定文本，ZIP 和 PNG 使用下载链接。
- 运行记录按技能资源保存。插件有产物与无产物两类记录各保留最近 30 次，与普通技能的运行记录分开计算。长期保存的工程请下载。单次输出总量上限为 8 MiB，最多 16 个文件。
- `pcb_route` 会检查未布通网络及成功数，`pcb_pour` 会检查各层填充结果。客户端已保存但检查失败时仍可取副本复核。布线后需再查 `pcb_drc` 和 `net_compare`，同时看 `skipped` 中有哪些规则没有执行。

## 脚本对应关系

技能包的 `scripts/` 目录有 72 个 JavaScript 文件。53 项工具直接调用其中 34 个业务入口。`artifact_read` 在后端读取本插件已有结果。下表列出相对 `scripts/` 的路径。

| 业务组 | 工具 | 入口 |
| --- | --- | --- |
| 需求与电路设计 | 获取需求模板 `intake_template` | `intake.js template` |
| 需求与电路设计 | 查看需求字段 `intake_fields` | `intake.js fields` |
| 需求与电路设计 | 检查需求完整性 `intake_check` | `intake.js check` |
| 需求与电路设计 | 生成设计草案 `intake_resolve` | `intake.js resolve` |
| 需求与电路设计 | 列出电路模板 `recipe_list` | `recipe.js list` |
| 需求与电路设计 | 查看电路模板 `recipe_show` | `recipe.js show` |
| 需求与电路设计 | 组合电路模板 `recipe_apply` | `recipe.js apply` |
| 需求与电路设计 | 检查设计意图 `design_intent` | `intent.js` |
| 需求与电路设计 | 预览设计修复 `fix_preview` | `autofix.js` |
| 需求与电路设计 | 生成修复副本 `fix_copy` | `autofix.js` |
| 工程与元件库 | 新建工程 `project_init` | `init.js` |
| 工程与元件库 | 读取器件几何 `design_geometry` | `build.js` |
| 工程与元件库 | 构建工程 `project_build` | `build.js` |
| 工程与元件库 | 构建并审计 `board_pipeline` | `make-board.js` |
| 工程与元件库 | 查询元件库 `library_list` | `load-library.js list` |
| 工程与元件库 | 查看库条目 `library_show` | `load-library.js show` |
| 工程与元件库 | 创建电源符号 `library_power` | `load-library.js power` |
| 工程与元件库 | 创建网络端口 `library_port` | `load-library.js port` |
| 工程与元件库 | 生成原理图符号 `symbol_create` | `generate-symbol.js from-pins` |
| 工程与元件库 | 生成封装 `footprint_create` | `generate-footprint.js from-pads` |
| 工程与元件库 | 导入元件库 `library_import` | `tools/split-elibu.js` |
| 工程与元件库 | 导出交付副本 `project_finalize` | `cleanup.js` |
| 原理图编辑 | 放置元器件 `sch_place` | `add-symbol.js` |
| 原理图编辑 | 读取引脚坐标 `sch_pin_points` | `pins.js` |
| 原理图编辑 | 绘制导线 `sch_wire` | `add-wire.js` |
| 原理图编辑 | 设置网络标签 `sch_label` | `add-netlabel.js` |
| 原理图编辑 | 添加标注 `sch_text` | `add-text.js` |
| 原理图编辑 | 绘制原理图图形 `sch_shape` | `add-shape.js` |
| 原理图编辑 | 修改位号 `refdes_set` | `set-refdes.js set` |
| 原理图编辑 | 批量重排位号 `refdes_renumber` | `set-refdes.js renumber` |
| PCB 编辑 | 放置 PCB 封装 `pcb_place` | `add-footprint.js` |
| PCB 编辑 | 绘制 PCB 图形 `pcb_shape` | `add-pcb-shape.js` |
| PCB 编辑 | 添加丝印文字 `pcb_text` | `add-pcb-text.js` |
| PCB 编辑 | 设置禁布区 `pcb_keepout` | `add-region.js` |
| 工程检查与审计 | 校验工程结构 `project_validate` | `validate.js` |
| 工程检查与审计 | 检查电气规则 `sch_erc` | `erc.js` |
| 工程检查与审计 | 检查 PCB 规则 `pcb_drc` | `drc.js` |
| 工程检查与审计 | 检查焊盘与过孔 `pcb_padcheck` | `padcheck.js` |
| 工程检查与审计 | 检查三维碰撞 `pcb_collision` | `audit3d.js` |
| 工程检查与审计 | 读取网表 `netlist_read` | `netlist.js` |
| 工程检查与审计 | 审计网表 `netlist_audit` | `netlist.js` |
| 工程检查与审计 | 对比原理图与 PCB `net_compare` | `netcheck.js` |
| 工程检查与审计 | 检查布局质量 `layout_lint` | `lint-layout.js` |
| 工程检查与审计 | 审查布局意图 `layout_review` | `layout-review.js` |
| 工程检查与审计 | 生成工程报告 `project_report` | `report.js` |
| 工程检查与审计 | 读取结果文件 `artifact_read` | Coze 文件存储 |
| 客户端操作 | 诊断 EDA 客户端 `client_status` | `eda.js doctor` |
| 客户端操作 | 搜索器件 `part_search` | `eda.js search` |
| 客户端操作 | 查询库引脚 `part_pins` | `eda.js pins` |
| 客户端操作 | 导出客户端网表 `client_netlist` | `eda.js netlist` |
| 客户端操作 | 客户端原理图检查 `client_sch_drc` | `eda.js sch-drc` |
| 客户端操作 | 截取工程图片 `project_screenshot` | `eda.js screenshot` |
| 客户端操作 | 自动铺铜 `pcb_pour` | `eda.js pour` |
| 客户端操作 | 自动布线 `pcb_route` | `eda.js route` |

32 个 `lib/` 文件由业务入口内部调用。`depcheck.js`、`eval.js`、`pack.js`、`tools/audit-format.js` 和 `tools/extract-example.js` 用于维护、测试或打包。`open.js` 会打开桌面窗口。这六项没有注册成工具。执行器固定入口、参数和输出位置，未开放任意脚本、`eda run`、`--gen`、`--cli` 或主机文件路径。

## 验证

在本目录用 Windows PowerShell 测试。客户端测试使用临时工程，需配置 `EPRJ3_CLIENT` 为实际 EXE 路径。未设置时会跳过该测试。

```powershell
$env:EPRJ3_PACKAGE = (Resolve-Path ../../../.runtime/easyeda-packages/easyeda-eprj3-skill.zip).Path
python -B -m unittest discover -s runtime -p test_eprj3.py -v
python -B check_web.py /opt/ai-local/coze-studio-0.5.1/chipflow/releases --wsl
```

[后端绑定测试](eprj3_binding_test.go) 使用 Coze 插件仓库、执行服务和工作流工具节点。默认验证已保存工具和权限。在 WSL 中使用绝对路径设置 `EPRJ3_WORKER`、`EPRJ3_PACKAGE`、`EPRJ3_PYTHON` 和 `EPRJ3_NODE` 后，构建测试还会启动独立的临时执行器，连接 Windows Python 和 Node，验证建工程、校验、模板与文件读取。
