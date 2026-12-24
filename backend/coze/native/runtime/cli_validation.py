"""Argument and authorization checks for the 18 native plugin operations."""
import base64
import hashlib
import json
import re

from cli_contract import HELP, TOOLS, parameter

MAX_FILE = 8 << 20
SAFE_SCRIPTS = frozenset({
    "return await eda.dmt_Pcb.getAllPcbsInfo();",
    "return await eda.dmt_Schematic.getAllSchematicsInfo();",
})
SCOPE = ("user", "space", "task")
SESSION_COMMANDS = {"cli_session_close", "cli_session_abort", "cli_functions", "cli_doc_external", "cli_invoke"}


def scope(req):
    fields = [req.get(k) for k in SCOPE]
    if not all(isinstance(v, str) and re.fullmatch("[1-9][0-9]{0,19}", v) for v in fields):
        raise ValueError("缺少可信的用户、空间或工作流任务")
    return "-".join(fields)


def artifact(req):
    item = req.get("artifact") or {}
    try:
        data = base64.b64decode(item["data"], validate=True)
    except (ValueError, TypeError, KeyError) as exc:
        raise ValueError("缺少受控产物") from exc
    if not 0 < len(data) <= MAX_FILE or hashlib.sha256(data).hexdigest() != item.get("sha256"):
        raise ValueError("产物大小或版本摘要不符")
    return data


def validate(req):
    scope(req)
    op, body = req["operation"], req.get("body")
    if op not in TOOLS or not isinstance(body, dict):
        raise ValueError("无效的 CLI 工具请求")
    spec = TOOLS[op]["params"]
    if set(body) - set(spec):
        raise ValueError("包含未登记的 CLI 参数")
    for key, desc in spec.items():
        meta, required = parameter(desc)
        if key not in body and not required:
            continue
        val = body.get(key)
        if type(val) is not {"boolean": bool, "string": str, "integer": int, "object": dict}[meta["type"]]:
            raise ValueError("缺少参数或类型不匹配 " + key)
        if isinstance(val, str) and (not val.strip() or "\0" in val or len(val.encode()) > (24000 if key == "code" else 512)):
            raise ValueError("无效的字符串 " + key)
    for key in ("class_name", "method_name", "fn", "ext_uuid", "session"):
        if key in body and not re.fullmatch(r"[\w][\w.-]{0,159}", body[key]):
            raise ValueError("无效标识符 " + key)
    for key in ("query", "search"):
        if key in body and not re.fullmatch(r"[\w.][\w. /-]{0,127}", body[key]):
            raise ValueError("请使用短关键词")
    if "command" in body and body["command"] not in HELP:
        raise ValueError("仅支持已登记的 CLI 子命令")
    if "method_name" in body and "class_name" not in body:
        raise ValueError("method_name 必须配合 class_name")
    if "search" in body and "class_name" in body:
        raise ValueError("search 和 class_name 不能同时使用")
    if "target" in body and body["target"] not in ("offline", "half_offline"):
        raise ValueError("仅允许 offline 或 half_offline")
    if not 1 <= body.get("max_problems", 10) <= 100:
        raise ValueError("max_problems 仅支持 1–100")
    if op == "cli_detect" and not 1 <= body.get("timeout", 20) <= 300:
        raise ValueError("探测超时应为 1–300 秒")
    if op == "cli_invoke":
        source = {"code", "code_file", "fn"} & body.keys()
        if len(source) > 1:
            raise ValueError("code、code_file、fn 不能同时指定")
        if not source:
            # Normalize before the approval digest is computed. The default
            # registered function is never one of the pre-approved scripts.
            body["fn"] = "run"
        if body.get("fn", "").startswith("cf_"):
            raise ValueError("脚本产物编号须传给 code_file，不能作为注册函数名")
        if "code" in body and body["code"].lstrip().startswith("--"):
            raise ValueError("不能将命令参数作为脚本")
        if not 1 <= body.get("timeout", 60000) <= 600000:
            raise ValueError("本机 invoke 预算为 1–600000 毫秒")
        if len(json.dumps(body.get("args", {}), allow_nan=False)) > 12000:
            raise ValueError("args 太大，请缩小参数")
    for key in ("path", "file", "code_file"):
        if key in body:
            if not re.fullmatch(r"cf_[0-9a-f]{32}_[0-9a-f]{32}_[0-9]+", body[key]):
                raise ValueError("请使用平台 artifact_id，禁止路径")
            data = artifact(req)
            if key == "code_file":
                if not req["artifact"]["name"].lower().endswith(".js") or b"\0" in data:
                    raise ValueError("请提供编辑器 JavaScript 文件")
                data.decode("utf8")
            if key == "file":
                data.decode("utf8")
            if key == "path" and not req["artifact"]["name"].lower().endswith((".zip", ".eprj", ".eprj2", ".eprj3", ".elib")):
                raise ValueError("请使用受控工程 ZIP 或工程文件")
    return body


def built_in(req):
    body = req["body"]
    if req["operation"] != "cli_invoke" or body.get("ext_uuid", "eda") != "eda" or body.get("args"):
        return False
    code = artifact(req).decode("utf8") if "code_file" in body else body.get("code", "")
    return code.strip() in SAFE_SCRIPTS


def needs_approval(req):
    op = req["operation"]
    if TOOLS[op]["level"] == "admin":
        return True
    if op == "cli_invoke":
        return not built_in(req)
    return op == "cli_open" and not req["body"].get("headless", True)


def fingerprint(req):
    """A grant covers the exact principal, root run, session, source, revision and arguments."""
    descriptor = dict(scope=scope(req), operation=req["operation"], body=req["body"],
                      artifact=req.get("artifact", {}).get("sha256"), revision=req.get("revision"))
    return hashlib.sha256(json.dumps(descriptor, sort_keys=True, allow_nan=False).encode()).hexdigest()
