"""One built-in Coze plugin. IDs are persisted in the workflow, independent of display order."""
from dataclasses import dataclass

PLUGIN = 987
DISPLAY_NAME = "EasyEDA EPRJ3"
VERSION = "v1.0.0"
GROUPS = {
    "design": "需求与电路设计",
    "project": "工程与元件库",
    "schematic": "原理图编辑",
    "pcb": "PCB 编辑",
    "review": "工程检查与审计",
    "client": "客户端操作",
}


@dataclass(frozen=True)
class Tool:
    id: int
    name: str
    title: str
    summary: str
    group: str
    script: str
    command: str
    fields: tuple
    mode: str


TOOLS = {}


def add(index, name, title, summary, group, entry, fields="", mode="read"):
    script, _, command = entry.partition(" ")
    if name in TOOLS or group not in GROUPS:
        raise ValueError(name)
    TOOLS[name] = Tool(9870000 + index, name, title, summary, group, "scripts/" + script + ".js" if script else "",
                       command, tuple(fields.split()), mode)


add(1, "intake_template", "获取需求模板", "获取 EPRJ3 需求表单，填写后交给 intake_check。", "design", "intake template")
add(2, "intake_fields", "查看需求字段", "列出必填项、追问项和默认值。", "design", "intake fields")
add(3, "intake_check", "检查需求完整性", "检查需求，遇到 needs_input 时按缺失项追问。", "design", "intake check", "requirement!")
add(4, "intake_resolve", "生成设计草案", "按需求匹配电路模板，返回计划和 design 引用，仍需明确布局布线。", "design", "intake resolve", "requirement! recipes params", "design")
add(5, "recipe_list", "列出电路模板", "列出参数化电路模板、器件与功能块。", "design", "recipe list")
add(6, "recipe_show", "查看电路模板", "查看指定电路模板的参数和设计明细。", "design", "recipe show", "recipe!")
add(7, "recipe_apply", "组合电路模板", "合并子电路并返回新 design 引用，支持参数覆盖和网络重命名。", "design", "recipe apply", "recipe! design params rename suffix device", "design")
add(8, "design_intent", "检查设计意图", "检查极性、去耦、声明的差分对和分压比。", "design", "intent", "design! strict")
add(9, "fix_preview", "预览设计修复", "预览可自动修复的设计问题与差异。", "design", "autofix", "design!")
add(10, "fix_copy", "生成修复副本", "把机械修复写入新的设计文件，原设计保持不变。", "design", "autofix", "design!", "design")

add(11, "project_init", "新建工程", "创建空白原理图与 PCB，返回 project 引用。", "project", "init", "name schematic sheet pcb board_w board_h panel", "create")
add(12, "design_geometry", "读取器件几何", "解析设计中的符号和封装几何，供模型安排布局。系统库可能需要客户端。", "project", "build", "design!")
add(13, "project_build", "构建工程", "按 design 中指定的布局布线构建新工程并运行检查，返回 project 引用。", "project", "build", "design! schematic_only", "create")
add(14, "board_pipeline", "构建并审计", "从显式设计构建新工程，生成网表审计与构建摘要。", "project", "make-board", "design!", "create")
add(15, "library_list", "查询元件库", "列出预设符号和封装，提供 project 时包含临时库。", "project", "load-library list", "project")
add(16, "library_show", "查看库条目", "读取预设或工程临时库的指定条目。", "project", "load-library show", "name! project")
add(17, "library_power", "创建电源符号", "在临时库生成指定网络的电源符号。", "project", "load-library power", "project! net! style name", "edit")
add(18, "library_port", "创建网络端口", "在临时库生成指定网络的端口。", "project", "load-library port", "project! net! name", "edit")
add(19, "symbol_create", "生成原理图符号", "用引脚规格生成临时符号，使用 sch_place 放置。", "project", "generate-symbol from-pins", "project! name! pins! designator pitch description tags", "edit")
add(20, "footprint_create", "生成封装", "用焊盘规格生成临时封装，使用 pcb_place 放置。", "project", "generate-footprint from-pads", "project! name! pads! designator outline silk description tags", "edit")
add(21, "library_import", "导入元件库", "把 .elibu 文本中的符号和封装拆分到工程临时库。", "project", "tools/split-elibu", "project! elibu!", "edit")

SHEET = "project! sch! sheet! "
add(22, "sch_place", "放置元器件", "在图页放置符号，可关联封装与位号。", "schematic", "add-symbol", SHEET + "symbol! x! y! footprint refdes name rotation", "edit")
add(23, "sch_pin_points", "读取引脚坐标", "读取图页上已放置的器件引脚坐标，供布线定位。", "schematic", "pins", "project! sch sheet")
add(24, "sch_wire", "绘制导线", "按显式线段连接原理图引脚，可指定网络名。", "schematic", "add-wire", SHEET + "segs! net hide_net", "edit")
add(25, "sch_label", "设置网络标签", "按已有导线上的坐标设置网络名。", "schematic", "add-netlabel", SHEET + "at! net!", "edit")
add(26, "sch_text", "添加标注", "向图页添加文字、旋转和对齐属性。", "schematic", "add-text", SHEET + "value! x! y! rotation size align", "edit")
add(27, "sch_shape", "绘制原理图图形", "绘制非电气图形，矩形用 x1,y1,x2,y2，圆用 cx,cy,r，弧用 start,mid,end。", "schematic", "add-shape", SHEET + "shape! x1 y1 x2 y2 radius rotation pts closed cx cy r rx ry start mid end", "edit")
add(28, "refdes_set", "修改位号", "按旧位号修改原理图或 PCB 位号。提供 sch 和 sheet 或 pcb。", "schematic", "set-refdes set", "project! designator! value! sch sheet pcb", "edit")
add(29, "refdes_renumber", "批量重排位号", "按前缀重新编号，提供 sch 和 sheet 或 pcb。之后用 net_compare 复核。", "schematic", "set-refdes renumber", "project! prefix! start sch sheet pcb", "edit")

BOARD = "project! pcb! "
add(30, "pcb_place", "放置 PCB 封装", "放置符号与封装对，可设置焊盘网络映射。", "pcb", "add-footprint", BOARD + "symbol! footprint! x! y! angle refdes name nets", "edit")
add(31, "pcb_shape", "绘制 PCB 图形", "绘制图形，矩形用 x,y,w,h，圆用 cx,cy,r，弧用端点与 angle。", "pcb", "add-pcb-shape", BOARD + "shape! x y w h pts closed cx cy r x1 y1 x2 y2 angle layer width", "edit")
add(32, "pcb_text", "添加丝印文字", "设置板上文字、图层、字号、镜像和角度。", "pcb", "add-pcb-text", BOARD + "value! x! y! layer size angle origin mirror", "edit")
add(33, "pcb_keepout", "设置禁布区", "在指定层创建矩形或多边形禁布区。", "pcb", "add-region", BOARD + "shape! prohibit! layer x y w h pts width name", "edit")

add(34, "project_validate", "校验工程结构", "校验 EPRJ3 目录、索引、引用和文档。", "review", "validate", "project!")
add(35, "sch_erc", "检查电气规则", "运行电气规则检查，可对照设计。", "review", "erc", "project! design strict")
add(36, "pcb_drc", "检查 PCB 规则", "检查铜间距、线宽、板边、连通性及制造规则。", "review", "drc", "project! pcb design clearance min_track edge pour_net min_score strict")
add(37, "pcb_padcheck", "检查焊盘与过孔", "检查焊盘、过孔、孔与阻焊的几何关系。", "review", "padcheck", "project! pcb strict")
add(38, "pcb_collision", "检查三维碰撞", "通过客户端导出 OBJ 后检查器件实体相交，需核对模型覆盖情况。", "review", "audit3d", "project! pcb strict")
add(39, "netlist_read", "读取网表", "读取原理图网表，开启 from_pcb 时读取 PCB 焊盘网络。", "review", "netlist", "project! sheet from_pcb unconnected")
add(40, "netlist_audit", "审计网表", "比较设计规格与实际网络，导出审计 JSON。", "review", "netlist", "project! design!")
add(41, "net_compare", "对比原理图与 PCB", "检查原理图与 PCB 网络一致性。", "review", "netcheck", "project! design")
add(42, "layout_lint", "检查布局质量", "检查几何及可读性，返回布局评分。", "review", "lint-layout", "project! strict min_score")
add(43, "layout_review", "审查布局意图", "按 design 与可选的几何信息，检查布局布线约束。", "review", "layout-review", "design! geometry strict")
add(44, "project_report", "生成工程报告", "生成 Markdown 报告，未提供构建报告的项目会标记未知。", "review", "report", "project! design report")

add(45, "client_status", "诊断 EDA 客户端", "检查本机编辑器版本与连接状态。", "client", "eda doctor")
add(46, "part_search", "搜索器件", "按关键词 q 或立创编号 lcsc 搜索系统库。", "client", "eda search", "q lcsc limit page")
add(47, "part_pins", "查询库引脚", "按 lcsc、q 或 device 读取器件引脚定义。", "client", "eda pins", "lcsc q device sub_part")
add(48, "client_netlist", "导出客户端网表", "由客户端生成并导出网表 JSON。", "client", "eda netlist", "project!")
add(49, "client_sch_drc", "客户端原理图检查", "由客户端运行原理图 DRC 并列出违规项。", "client", "eda sch-drc", "project!")
add(50, "project_screenshot", "截取工程图片", "由客户端截取指定原理图页或 PCB 图片。", "client", "eda screenshot", "project! doc page")
add(51, "pcb_pour", "自动铺铜", "对首块 PCB 的指定网络、矩形范围和层铺铜并保存副本。", "client", "eda pour", "project! net! outline! layers", "edit")
add(52, "pcb_route", "自动布线", "对首块 PCB 自动布线并保存副本，随后运行 pcb_drc 和 net_compare。", "client", "eda route", "project!", "edit")

add(53, "project_finalize", "导出交付副本", "工程校验通过后清理副本中的临时库并生成 project.zip，原快照可继续编辑。", "project", "cleanup", "project!", "edit")

add(54, "artifact_read", "读取结果文件", "用前序工具的 run 和 files 中的文件名分段读取设计、网表或审计报告，next 为 0 表示读完。", "review", "", "run! file! offset", "artifact")


TEXT = {
    "requirement": "填写后的 intake_template 对象，传 JSON 字符串",
    "design": "design.json 的 JSON 字符串或前序工具返回的 design 引用",
    "geometry": "design_geometry 返回的几何 JSON 字符串或引用",
    "report": "project_build 返回的 report 引用或构建报告 JSON 字符串",
    "project": "前序工具返回的 32 位 project 快照 ID，使用最近一次写入的返回值",
    "recipe": "recipe_list 中的模板名，例如 led-indicator", "recipes": "模板名，多个用英文逗号分隔",
    "params": "参数覆盖，例如 cin=22uF,cout=22uF", "rename": "网络重命名，例如 VOUT=3V3",
    "suffix": "冲突器件后缀，例如 _2", "device": "器件型号", "name": "工程、元件或库条目名，不带路径",
    "schematic": "原理图名，默认 Schematic1", "sch": "原理图名，例如 Schematic1",
    "sheet": "图页名，例如 P1", "pcb": "PCB 名，例如 PCB1", "symbol": "符号库名，例如 RES",
    "footprint": "封装库名，例如 R0603", "refdes": "位号，例如 R1", "designator": "位号或新库条目的位号前缀",
    "prefix": "需重排的位号前缀", "net": "网络名", "value": "文字或新位号", "style": "电源符号方向",
    "segs": "线段 x1,y1,x2,y2;...，单位 mil", "at": "导线上的 x,y，单位 mil", "nets": "焊盘网络，如 1:VCC,2:GND",
    "pins": "引脚 num:name;... 或 num:name:x:y:rot;...", "pads": "焊盘 num:x:y:w:h[:holeDiameter];...，单位 mil",
    "description": "说明", "tags": "逗号分隔的标签", "silk": "封装丝印规格", "elibu": "导出的 .elibu UTF-8 文件全文",
    "pts": "逗号分隔的顶点坐标 x1,y1,x2,y2,...，单位 mil", "shape": "图形类型", "start": "起点 x,y",
    "mid": "中点 x,y", "end": "终点 x,y", "prohibit": "禁布项，用逗号分隔 COMPONENT,VIA,TRACK,FILL,COPPER,PLANE",
    "pour_net": "待检查的铺铜网络", "q": "搜索关键词", "lcsc": "立创编号 C 加数字", "sub_part": "子部件名",
    "doc": "截图文档类型", "layers": "铺铜层号，用逗号分隔，例如 1,2", "outline": "矩形边界 x1,y1,x2,y2，单位 mil",
    "align": "文字对齐方式，例如 CENTER_MIDDLE 或 LEFT_BOTTOM", "run": "前序 EPRJ3 工具返回的运行记录 ID",
    "file": "files 中的文本文件名，例如 netlist.json 或 project-report.md",
}
BOOLEANS = dict(panel="创建面板", schematic_only="仅构建原理图", hide_net="隐藏网名", closed="闭合图形",
                strict="警告也判为未通过", from_pcb="读取 PCB 网表", unconnected="列出未连接引脚")
INTEGERS = dict(offset="起始字节偏移，首次传 0 或留空，之后传上次返回的 next", layer="层号", origin="文字锚点 0–8", mirror="镜像 0 或 1", page="页码，从 1 开始",
                limit="返回条数，1–50", min_score="最低评分 0–100")
NUMBERS = dict(board_w="板宽", board_h="板高", width="线宽", pitch="引脚间距", radius="圆角半径", size="字号",
               min_track="最小线宽", clearance="最小间距", edge="板边距离",
               **{k: k for k in "x y x1 y1 x2 y2 w h cx cy r rx ry".split()})
ENUMS = {"style": ["up", "down"], "doc": ["sch", "pcb"]}


def parameters(tool):
    props, required = {}, []
    for token in tool.fields:
        key = token.rstrip("!")
        if token.endswith("!"):
            required.append(key)
        kind, choices = "string", ENUMS.get(key)
        if key == "shape":
            choices = ["rect", "poly"]
            if tool.name != "pcb_keepout":
                choices += ["circle", "arc"]
            if tool.name == "sch_shape":
                choices += ["ellipse", "bezier"]
        if key in BOOLEANS:
            kind, desc = "boolean", BOOLEANS[key]
        elif key in INTEGERS:
            kind, desc = "integer", INTEGERS[key]
        elif key in NUMBERS:
            kind, desc = "number", NUMBERS[key] + "（mil）"
        elif key in ("angle", "rotation"):
            kind, desc = "number", "角度（度）"
        elif key == "start" and tool.name == "refdes_renumber":
            kind, desc = "integer", "起始位号数字"
        elif key == "outline" and tool.name == "footprint_create":
            desc = "封装外框 R,x,y,w,h，单位 mil"
        else:
            desc = TEXT[key]
        if tool.group == "schematic" or tool.name == "symbol_create":
            desc = desc.replace("mil", "原理图单位，Y 向上，1 单位为 10 mil")
        props[key] = dict(type=kind, description=desc)
        if choices:
            props[key]["description"] += "，可选值 " + "、".join(choices)
            props[key]["enum"] = choices
    schema = dict(type="object", properties=props)
    if required:
        schema["required"] = required
    return schema
