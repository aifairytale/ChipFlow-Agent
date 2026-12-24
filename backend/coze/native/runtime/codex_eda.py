"""Windows stdio tool for a single Codex job. No network listener or Studio API.

Only the trusted launcher supplies the packages, interpreters and destinations.
The model never selects an executable or an arbitrary filesystem path.
"""
import base64
import json
import os
from pathlib import Path
import queue
import secrets
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parent))
import native_policy as policy
import windows_runtime as runtime
from runner import is_link

LIMIT = 12 << 20


def tool(config, rules):
    entries = {}
    for slug, item in config["skills"].items():
        rule = policy.approved(item, rules)
        scripts = rule["scripts"] if config.get("allowScripts", True) else []
        entries[slug] = scripts + ([policy.CLI_NAME] if config["eda"] and rule.get("eda") else [])
    schema = {
        "type": "object", "additionalProperties": False, "required": ["skill", "script"],
        "properties": {
            "skill": {"type": "string", "enum": list(entries)},
            "script": {"type": "string", "description": "Exact approved script path or lceda-pro. No interpreter."},
            "args": {"type": "array", "items": {"type": "string"}, "maxItems": 64},
            "inputs": {"type": "array", "maxItems": 32, "items": {
                "type": "object", "required": ["name"], "additionalProperties": False,
                "properties": {
                    "name": {"type": "string", "description": "Relative to inputs/. Example: device.json"},
                    "text": {"type": "string", "description": "UTF-8 file contents. Omit to use the file already in skills/<skill>/inputs/."},
                }}},
            "stdin": {"type": "string"},
            "outputs": {"type": "array", "maxItems": 16, "items": {"type": "string"},
                        "description": "Files or directories to keep, relative to the package root. Defaults to outputs/*."},
        }}
    return dict(name="run_eda", inputSchema=schema, description=(
        "Run the selected Studio package directly on Windows with access to the installed EDA client. "
        "Each call gets a clean copy. Supply inputs explicitly, use inputs/<name> and outputs/<path> in args. "
        "For CLI status use script lceda-pro, args [\"doctor\"]. Approved entries by skill: " +
        json.dumps(entries, ensure_ascii=False)))


def execute(config, arguments, rules, cancel=None):
    if not isinstance(arguments, dict) or arguments.keys() - {"skill", "script", "args", "inputs", "stdin", "outputs"}:
        raise ValueError("Unexpected arguments")
    slug = arguments["skill"]
    if slug not in config["skills"]:
        raise ValueError("Skill not selected")
    if not config.get("allowScripts", True) and arguments["script"] != policy.CLI_NAME:
        raise ValueError("Script execution disabled for this task")
    item = config["skills"][slug]
    req = dict(archive=item["archive"], root=item.get("root", ""), script=arguments["script"],
               args=arguments.get("args", []), stdin=arguments.get("stdin", ""),
               outputs=arguments.get("outputs", []), inputs=[])
    policy.validate_entry(req, rules)
    if not isinstance(req["stdin"], str) or len(req["stdin"].encode()) > (1 << 20):
        raise ValueError("Invalid stdin")
    if not isinstance(req["outputs"], list) or len(req["outputs"]) > 16:
        raise ValueError("Invalid outputs")
    for name in req["outputs"]:
        policy.portable(name)
    inputs = arguments.get("inputs", [])
    if not isinstance(inputs, list) or len(inputs) > 32:
        raise ValueError("Invalid inputs")
    size = 0
    for entry in inputs:
        name = policy.portable(entry["name"])
        if "text" in entry:
            data = entry["text"].encode("utf-8")
        else:
            source = Path(config["workspace"]) / "skills" / slug / "inputs" / name
            if (any(is_link(p) for p in [source, *source.parents]) or not source.is_file()
                    or source.stat().st_nlink != 1 or source.stat().st_size > (8 << 20)):
                raise ValueError("Missing, linked or oversized input")
            with source.open("rb") as f:
                data = f.read((8 << 20) + 1)
        size += len(data)
        if len(data) > (8 << 20) or size > (16 << 20):
            raise ValueError("Input exceeds limits")
        req["inputs"].append({"name": name, "data": base64.b64encode(data).decode()})
    result = runtime.run(req, Path(config["node"]), Path(config["eda"]) if config["eda"] else None,
                         rules, cancel, Path(config["pwsh"]) if config.get("pwsh") else None)
    files = result.pop("files")
    result["paths"] = []
    if files:
        folder = Path(config["output"]) / secrets.token_hex(8)
        if any(is_link(p) for p in folder.parents):
            raise ValueError("Linked destination")
        folder.mkdir()
        for file in files:
            name = policy.portable(file["name"])
            if "/" in name:
                raise ValueError("Unexpected artifact path")
            dest = folder / name
            with dest.open("xb") as f:
                f.write(base64.b64decode(file["data"], validate=True))
            result["paths"].append(str(dest))
    return result


def handle(request, config, rules, audit, cancel):
    method, params = request["method"], request.get("params", {})
    if method == "initialize":
        return dict(protocolVersion=params["protocolVersion"], capabilities={"tools": {}},
                    serverInfo={"name": "chipflow_eda", "version": "1.0"})
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [tool(config, rules)]}
    if method != "tools/call" or params.get("name") != "run_eda":
        return None
    args = params["arguments"]
    try:
        result = execute(config, args, rules, cancel)
        with audit.open("a", encoding="utf-8") as f:
            f.write(json.dumps([args["skill"], args["script"], result["exit_code"]]) + "\n")
        return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                "isError": result["exit_code"] != 0}
    except Exception as exc:
        return {"content": [{"type": "text", "text": str(exc)[:500] or type(exc).__name__}], "isError": True}


def main(path):
    config = json.loads(path.read_text(encoding="utf8"))
    rules = policy.load_rules(config["policy"])
    messages = queue.Queue(maxsize=32)
    active = {}

    def reader():
        try:
            with os.fdopen(os.dup(sys.stdin.fileno()), "rb") as stream:
                while line := stream.readline(LIMIT + 1):
                    if len(line) > LIMIT:
                        break
                    msg = json.loads(line)
                    if msg.get("method") == "notifications/cancelled":
                        event = active.get(msg.get("params", {}).get("requestId"))
                        if event:
                            event.set()
                    elif "id" in msg and "method" in msg:
                        active[msg["id"]] = threading.Event()
                        messages.put(msg)
        finally:
            for event in list(active.values()):
                event.set()
            messages.put(None)

    threading.Thread(target=reader, daemon=True).start()
    while msg := messages.get():
        response = {"id": msg["id"], "jsonrpc": "2.0"}
        event = active[msg["id"]]
        try:
            if event.is_set() and msg["method"] == "tools/call":
                continue
            result = handle(msg, config, rules, path.with_name("audit.jsonl"), event)
            if result is None:
                response["error"] = {"code": -32601, "message": "Unknown method or tool"}
            else:
                response["result"] = result
        except (KeyError, TypeError, ValueError):
            response["error"] = {"code": -32602, "message": "Invalid parameters"}
        finally:
            event.set()
            active.pop(msg["id"], None)
        sys.stdout.buffer.write(json.dumps(response, ensure_ascii=False).encode() + b"\n")
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
