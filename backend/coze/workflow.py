"""Generate an editable six-node Coze Studio workflow, including Slate canvas notes."""

import json
import textwrap
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "ChipFlow_Badge_Design"
DESC = "提示符徽章｜需求与接口规划、贴片候选核验、本地 Agent 与 EDA 设计预检。仅提交候选工程，不能代替制造签核。"
START, MODEL, STOCK, AGENT, CHECK, END = "100001", "110001", "120001", "130001", "140001", "900001"


def outputs(*names):
    return [{"name": name, "type": "string"} for name in names]


def ref(block, name, alias=None):
    return dict(
        name=alias or name,
        input=dict(
            type="string",
            value=dict(
                type="ref",
                content=dict(source="block-output", blockID=block, name=name),
                rawMeta={"type": 1},
            ),
        ),
    )


def literal(key, x):
    t, raw = {str: ("string", 1), bool: ("boolean", 3), float: ("float", 4), int: ("integer", 2)}[
        type(x)
    ]
    return dict(
        name=key,
        input=dict(
            type=t,
            value=dict(type="literal", content=x if type(x) is bool else str(x), rawMeta={"type": raw}),
        ),
    )


def graph(model="100002", model_name="DeepSeek Flash"):
    nodes, notes, edges = [], [], []

    def add(idx, typ, title, body, ins=None, out=None, seconds=0):
        icon = {1: "start", 2: "end", 3: "llm", 5: "code"}[typ]
        data = dict(
            nodeMeta=dict(
                icon=f"default_icon/workflow_icon/icon-{icon}.jpg",
                title=title,
                subTitle={1: "开始", 2: "结束", 3: "大模型", 5: "代码"}[typ],
                description=body[0],
            )
        )
        if typ == 3:
            data["version"] = "3"
        if ins is not None:
            data["inputs"] = ins
            if seconds:
                ins["settingOnError"] = dict(processType=1, timeoutMs=seconds * 1000, retryTimes=0)
        if out is not None:
            data["outputs"] = out
        x = len(nodes) * 465
        if nodes:
            edges.append(dict(sourceNodeID=nodes[-1]["id"], targetNodeID=idx))
        nodes.append(dict(id=idx, type=str(typ), meta=dict(position=dict(x=x, y=90)), data=data))
        text = [{"type": "paragraph", "children": [{"text": s, "type": "text"}]} for s in [title, *body]]
        notes.append(
            dict(
                id=str(310000 + len(nodes)),
                type="31",
                meta=dict(position=dict(x=x, y=480)),
                data=dict(
                    size=dict(width=415, height=355),
                    inputs=dict(schemaType="slate", note=json.dumps(text, ensure_ascii=False)),
                ),
            )
        )

    add(
        START,
        1,
        "开始",
        [
            "输入｜input 为完整的自然语言硬件需求。",
            "agent 可填 codex 或 dsh，空值默认 codex。",
            "输出｜原文保留到工程记录。每次执行创建独立候选，不修改已接受工程。",
        ],
        out=[
            dict(
                name="input",
                type="string",
                required=True,
                description="设计需求，包含型号、接口、板框、供电及工艺",
            ),
            dict(
                name="agent", type="string", required=False, description="外部执行器 codex（默认）或 dsh"
            ),
        ],
    )
    system = """你是硬件系统工程师。根据原文提出可评审的电路方案，保留用户的准确型号、功能、尺寸、数量、总线和电源约束。区分已知、建议、未核实。不要自造 LCSC 料号、库存或签核。关注跨电压域、功耗和接口冲突，指出需要手册核对的假设。用中文返回 JSON，architecture 为电路拓扑与电源树字符串，interfaces 为分屏/总线与关键接口规划字符串，risks 为需用户决定和工程验证的问题字符串。每个值只能是字符串，不使用嵌套数组或对象，每项限 260 字。"""
    values = dict(
        generationDiversity="default_val",
        temperature=0.2,
        maxTokens=8192,
        spCurrentTime="false",
        spAntiLeak="",
        responseFormat=2,
        modleName=model_name,
        modelType=int(model),
        prompt="需求原文：{{input}}",
        enableChatHistory=False,
        chatHistoryRound=3,
        systemPrompt=system,
    )
    add(
        MODEL,
        3,
        "系统方案 · DeepSeek",
        [
            "输入｜用户原文。",
            "输出｜architecture 系统拓扑与电源树，interfaces 接口与分屏，risks 风险。",
            "提示｜保留约束，不猜库存、管脚和用户决策。",
        ],
        dict(inputParameters=[ref(START, "input")], llmParam=[literal(k, v) for k, v in values.items()]),
        outputs("architecture", "interfaces", "risks"),
        300,
    )

    def code(idx, title, body, inputs, names, file, timeout):
        source = (HERE / file).read_text(encoding="utf8")
        if file == "stock.py":
            rules = (HERE.parent / "eda/rules.py").read_text(encoding="utf8")
            source = source.replace("    from eda.rules import matches", textwrap.indent(rules, "    "))
        add(
            idx,
            5,
            title,
            body,
            dict(inputParameters=inputs, language=3, code=source),
            outputs(*names),
            timeout,
        )

    code(
        STOCK,
        "核对贴片候选 · Python",
        [
            "输入｜原文中的型号、封装、数量。",
            "操作｜按料号读取嘉立创国内贴片产品页，再取得同料号的实时库存数量。",
            "输出｜inventory 为 JSON 字符串，含时间、来源及候选。十分钟内复用同料号快照，保留实际查询时间。旧记录只作参考，缺货和未知分开标记。",
        ],
        [ref(START, "input")],
        ["inventory"],
        "stock.py",
        120,
    )
    code(
        AGENT,
        "外部 Agent · DSH / Codex",
        [
            "输入｜原文、agent、系统方案、接口、风险及库存。",
            "运行｜后端 ExternalAgent 通过本机任务目录调用所选 Agent，由 lceda-pro 建立工程并执行客户端 DRC。画布沿用代码表单。",
            "输出｜task_id、state、artifact。不得删除首行节点标记。",
        ],
        [
            ref(START, "input"),
            ref(START, "agent"),
            *[ref(MODEL, k) for k in ("architecture", "interfaces", "risks")],
            ref(STOCK, "inventory"),
        ],
        ["task_id", "state", "artifact"],
        "agent_form.py",
        1230,
    )
    final = ["status", "summary", "task_id", "agent", "evidence", "issues", "artifacts"]
    code(
        CHECK,
        "核验候选 · 提交评审",
        [
            "输入｜外部任务状态、候选文件索引、原始需求和库存证据。",
            "输出｜status、summary、task_id、agent、evidence、issues、artifacts。",
            "failed 表示执行异常，needs_human 表示需要评审。独立记录构建结果、同步后的网表、客户端 DRC 和缺料，禁止自动签核。",
        ],
        [
            ref(START, "input"),
            ref(STOCK, "inventory"),
            *[ref(AGENT, k) for k in ("task_id", "state", "artifact")],
        ],
        final,
        "verify.py",
        60,
    )
    add(
        END,
        2,
        "结束",
        [
            "返回｜评审结论、问题、证据、产物相对路径、系统方案和接口。",
            "按 task_id 在本机工程根目录定位候选。库存和工程报告随任务保存。",
            "注意｜工作流执行成功与板卡验收通过是两个状态。",
        ],
        dict(
            terminatePlan="returnVariables",
            inputParameters=[ref(CHECK, k) for k in final]
            + [ref(MODEL, "architecture"), ref(MODEL, "interfaces")],
        ),
    )
    return dict(nodes=nodes + notes, edges=edges, versions={"loop": "v2"})
