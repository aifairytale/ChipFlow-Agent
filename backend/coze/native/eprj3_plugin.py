"""Build all representations from the runtime catalog, without copying Skill source."""
import json

from runtime.eprj3_catalog import DISPLAY_NAME, PLUGIN, VERSION, GROUPS, TOOLS, parameters


def manifest():
    return [dict(id=t.id, name=t.name, group=t.group, title=t.title, summary=t.summary, mode=t.mode)
            for t in TOOLS.values()]


def picker_config():
    """Build the workflow picker and bound tree from the same tools as the Go catalog."""
    groups = {label: [t.name for t in TOOLS.values() if t.group == group]
              for group, label in GROUPS.items()}
    tools = {str(t.id): dict(name=t.name, title=t.title, summary=t.summary) for t in TOOLS.values()}
    return {str(PLUGIN): dict(name=DISPLAY_NAME, groups=groups, tools=tools)}


def install(conf, tool_dir):
    if {t.id for t in TOOLS.values()} != set(range(9870001, 9870001 + len(TOOLS))):
        raise ValueError("Check EPRJ3 plugin IDs")
    description = "嘉立创 EDA 专业版 · 工程与元件库、原理图、PCB、工程检查及客户端操作。需授权 easyeda-eprj3。"
    meta = {
        "plugin_id": PLUGIN, "version": VERSION, "plugin_type": 1,
        "openapi_doc_file": "chipflow_eprj3.json",
        "manifest": dict(schema_version="v1", name_for_model="chipflow_eprj3",
                         name_for_human=DISPLAY_NAME, description_for_model=description,
                         description_for_human=description, auth={"type": "none"},
                         logo_url="default_icon/workflow_icon/icon-code.jpg",
                         api={"type": "coze-studio-custom"}, common_params={}),
        "tools": [],
    }
    api = dict(openapi="3.0.1", info=dict(title=DISPLAY_NAME, version=VERSION, description=description),
               servers=[dict(url="https://chipflow.invalid")], paths={})
    fields = {
        "ok": ("boolean", "操作或检查是否通过，请结合 status 判断"),
        "status": ("string", "ok、needs_input、changes_available、failed_check 或 error"),
        "run": ("string", "运行记录 ID"),
        "project": ("string", "当前工程快照 ID，后续编辑请传此值"),
        "design": ("string", "新的设计文件引用"),
        "geometry": ("string", "器件几何引用"),
        "report": ("string", "构建报告引用"),
        "result": ("string", "脚本结果，长结果的完整内容见下载文件"),
        "message": ("string", "提示或错误信息"),
        "files": ("string", "JSON 文件列表，包含名称、大小与当前空间的下载链接，文本可用 artifact_read 读取"),
        "next": ("integer", "读取文件的下一段字节偏移，0 表示已读完"),
    }
    output = dict(type="object", properties={k: dict(type=t, description=d) for k, (t, d) in fields.items()})
    for t in TOOLS.values():
        uri = "/" + t.name
        meta["tools"].append(dict(tool_id=t.id, method="post", sub_url=uri))
        hint = " 返回新 project，后续操作使用新 ID。" if t.mode == "edit" else ""
        schema = parameters(t)
        api["paths"][uri] = {"post": dict(
            operationId=t.name, summary=t.summary + hint, tags=[GROUPS[t.group]],
            requestBody=dict(required=bool(schema.get("required")), content={"application/json": {"schema": schema}}),
            responses={"200": dict(description="EPRJ3 运行结果", content={"application/json": {"schema": output}})})}
    for target, content in [(conf / "eprj3_meta.json", [meta]), (conf / "eprj3_api.json", api),
                            (tool_dir / "eprj3_manifest.json", manifest())]:
        target.write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
