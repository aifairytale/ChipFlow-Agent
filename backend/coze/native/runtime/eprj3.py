"""Convert typed plugin arguments to fixed EPRJ3 2.2.13 script entry points."""
import base64
import json
import math
import re

import runner
from eprj3_catalog import TOOLS, parameters
from native_policy import approved, portable

JSON_INPUTS = {"design", "requirement", "geometry", "report"}
DOCUMENT_NAMES = {"name", "id", "title", "symbol", "footprint", "symbolName", "footprintName",
                  "sheet", "sheetName", "sheetNames", "pcb", "pcbName", "schematic", "sch", "projectName"}
FLAGS = {"params": "set", "rename": "net", "recipes": "recipe", "from_pcb": "pcb"}
JSON_TOOLS = {"intake_fields", "intake_check", "intake_resolve", "recipe_list", "recipe_show",
              "recipe_apply", "design_intent", "sch_pin_points", "project_validate", "sch_erc",
              "pcb_drc", "pcb_padcheck", "pcb_collision", "netlist_read", "net_compare", "layout_lint", "layout_review"}
CHECKS = {"design_intent", "project_validate", "sch_erc", "pcb_drc", "pcb_padcheck", "pcb_collision",
          "net_compare", "layout_lint", "layout_review"}


def check_request(req, rules):
    rule = approved(req, rules)
    if rule.get("eprj3_plugin") is not True or rule.get("name") != "easyeda-eprj3":
        raise ValueError("当前技能包未授权 EPRJ3 插件")
    if req.get("tool") not in TOOLS or not TOOLS[req["tool"]].script:
        raise ValueError("未知的 EPRJ3 工具")
    return rule


def safe_name(value):
    if not isinstance(value, str) or "/" in portable(value) or len(value) > 120:
        raise ValueError("文档、器件和库名称不得包含路径")


def check_tree(obj, names, parent="", depth=0):
    if depth > 45:
        raise ValueError("JSON 层级过深")
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key in ("__proto__", "constructor", "prototype"):
                raise ValueError("无效的 JSON 键")
            check_tree(value, names, key, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            check_tree(v, names, parent, depth + 1)
    elif isinstance(obj, str) and parent in names and obj:
        safe_name(obj)
    elif isinstance(obj, float) and not math.isfinite(obj):
        raise ValueError("无效的数值")


def validate(tool, body):
    schema = parameters(tool)
    if not isinstance(body, dict) or set(body) - schema["properties"].keys():
        raise ValueError("存在未定义的 EPRJ3 参数")
    data = {k: v for k, v in body.items() if v is not None and v != ""}
    for key in schema.get("required", []):
        if key not in data:
            raise ValueError("缺少参数 " + key)
    for key, value in data.items():
        prop = schema["properties"][key]
        kind = prop["type"]
        if kind == "string":
            if not isinstance(value, str) or not value.strip() or "\0" in value:
                raise ValueError("无效的文本参数 " + key)
            if key in JSON_INPUTS or key == "elibu":
                if len(value.encode()) > 2 << 20:
                    raise ValueError("输入文件过大")
                continue
            if len(value) > 16000 or value.startswith("--") or re.search(r"[\x00-\x1f]", value):
                raise ValueError("无效的参数 " + key)
            if key in DOCUMENT_NAMES or (key == "net" and tool.group == "project"):
                safe_name(value)
            if key in ("recipe", "recipes") and not re.fullmatch(r"[A-Za-z0-9_-]+(?:,[A-Za-z0-9_-]+)*", value):
                raise ValueError("无效的模板名")
            if key in ("params", "rename") and any(
                    not re.fullmatch(r"[\w.+-]+=[^,\\/:\x00]+", s) or s.split("=")[0] in {"__proto__", "prototype", "constructor"}
                    for s in value.split(",")):
                raise ValueError("参数格式应为 key=value,key=value")
            if key == "lcsc" and not re.fullmatch(r"C[0-9]+", value):
                raise ValueError("无效的立创编号")
        elif kind == "boolean":
            if type(value) is not bool:
                raise ValueError("需要布尔值 " + key)
        else:
            if type(value) not in (int, float) or not -1e8 <= value <= 1e8 or (kind == "integer" and int(value) != value):
                raise ValueError("无效的数值参数 " + key)
            if kind == "integer":
                data[key] = int(value)
            limits = {"limit": (1, 50), "page": (1, 10000), "min_score": (0, 100), "origin": (0, 8),
                      "mirror": (0, 1), "layer": (1, 10000)}
            if key in limits and not limits[key][0] <= value <= limits[key][1]:
                raise ValueError("参数超出范围 " + key)
        if "enum" in prop and value not in prop["enum"]:
            raise ValueError("不支持的枚举值 " + key)
    if tool.name in ("part_search", "part_pins") and not any(k in data for k in ("q", "lcsc", "device")):
        raise ValueError("请提供器件关键词或立创编号")
    if tool.name.startswith("refdes_") and (("sch" in data) != ("sheet" in data) or not ("sch" in data or "pcb" in data)):
        raise ValueError("需要 sch 和 sheet，或指定 pcb")
    return data


def blob(name, content):
    return dict(name=name, data=base64.b64encode(content.encode()).decode())


def prepare(req, rule, eda):
    tool = TOOLS[req["tool"]]
    if (tool.group == "client" or tool.name == "pcb_collision") and (not eda or not rule.get("eda")):
        raise ValueError("请先配置并授权本机 EDA 客户端")
    body = validate(tool, req.get("body") or {})
    args = [tool.command] if tool.command else []
    inputs = []
    project = "outputs/project"
    if "project" in body:
        if not re.fullmatch(r"[0-9a-f]{32}", body["project"]) or not req.get("snapshot"):
            raise ValueError("请提供有效的 project 快照 ID")
        inputs.append(dict(name="work", data=req["snapshot"], unpack=True))
        project = "inputs/work/project"
    if (tool.mode == "create" or "project" in body) and tool.name != "library_import":
        args.extend(["--dir", project])
    if tool.name == "design_geometry":
        args.extend(["--dir", project, "--geometry"])
    if tool.name == "recipe_apply":
        body.setdefault("design", '{"parts":[],"blocks":[],"nets":{},"powers":{}}')
    if "shape" in body:
        args.insert(0, body["shape"])
    for key, value in body.items():
        if key in ("project", "shape"):
            continue
        if key in JSON_INPUTS:
            try:
                obj = json.loads(value)
            except (ValueError, RecursionError):
                raise ValueError(key + " 须为有效的 JSON 对象或前序工具返回的引用") from None
            if not isinstance(obj, dict):
                raise ValueError(key + " 需要 JSON 对象")
            # Report and geometry labels like "Schematic1/P1" are data, never output paths.
            check_tree(obj, DOCUMENT_NAMES if key in ("requirement", "design") else ())
            file = key + ".json"
            inputs.append(blob(file, value))
            flag = {"requirement": "req"}.get(key, key)
            if key == "design" and tool.name == "recipe_apply":
                flag = "to"
            args.extend(["--" + flag, "inputs/" + file])
        elif key == "elibu":
            inputs.append(blob("library.elibu", value))
            args.extend(["--file", "inputs/library.elibu", "--out", project + "/.tmp/library"])
        else:
            flag = "--" + FLAGS.get(key, key.replace("_", "-"))
            if type(value) is bool:
                if value:
                    args.append(flag)
            else:
                args.extend([flag, str(value)])
    if tool.name in JSON_TOOLS:
        args.append("--json")
    if tool.mode == "design":
        args.extend(["--out", "outputs/design.json"])
    extra = {
        "intake_resolve": ["--no-cache"],
        "fix_preview": ["--diff"],
        "project_build": ["--report", "outputs/report.json"],
        "board_pipeline": ["--report", "outputs/build.json"],
        "netlist_audit": ["--audit", "outputs/audit.json"],
        "project_report": ["--out", "outputs/project-report.md"],
        "client_netlist": ["--out", "outputs/netlist.json"],
        "project_screenshot": ["--out", "outputs"],
        "pcb_route": ["--timeout", "540000"],
    }
    args.extend(extra.get(tool.name, []))
    # Discard every caller-supplied execution option. Only the host constructs argv and output paths.
    return dict(operation="eprj3", tool=tool.name, script=tool.script, args=args, inputs=inputs,
                archive=req["archive"], root=req["root"], outputs=[project] if tool.mode == "edit" else [])


def verdict(tool, code, text, parsed, stderr=""):
    name = tool.name
    if code == 1:
        if name == "intake_resolve" and "requirement incomplete" in stderr:
            return "needs_input"
        if name == "client_sch_drc" and isinstance(parsed, dict) and parsed.get("ok") is True:
            return "failed_check"
        if name == "intake_check" and isinstance(parsed, dict) and parsed.get("ready") is False:
            return "needs_input"
        if name == "fix_preview" and text.startswith("autofix --diff:"):
            return "changes_available"
        if name == "fix_copy" and text.startswith("autofix: applied") and runner.local("outputs/design.json").is_file():
            return "ok"
        if name in CHECKS and isinstance(parsed, dict):
            return "failed_check"
        if name in ("project_build", "board_pipeline") and (runner.local("outputs/report.json").exists()
                                                          or runner.local("outputs/build.json").exists()):
            return "failed_check"
    if code != 0:
        return "error"
    if tool.group == "client":
        if not isinstance(parsed, dict) or parsed.get("ok") is not True:
            return "error"
        value = parsed.get("value") or {}
        if name == "client_sch_drc" and value.get("total"):
            return "failed_check"
        if name == "pcb_route":
            route = value.get("result")
            if not (value.get("saved") and value.get("routed") and route):
                return "error"
            if isinstance(route, dict):
                if route.get("success") is False or route.get("failedNets"):
                    return "failed_check"
                total = route.get("totalNetsCount")
                if total is not None and route.get("successNetsCount") != total:
                    return "failed_check"
        if name == "pcb_pour":
            if not (value.get("saved") and value.get("pours")):
                return "error"
            if not all(p.get("filled") for p in value["pours"]):
                return "failed_check"
        if name == "project_screenshot" and not value.get("files"):
            return "error"
    if name == "library_import" and re.search(r"(?m)^0 entries written", text):
        raise ValueError("输入中没有可导入的元件库记录")
    if name == "netlist_audit":
        audit = json.loads(runner.local("outputs/audit.json").read_text(encoding="utf8"))
        if audit.get("mechanical", {}).get("ok") is False:
            return "failed_check"
    return "ok"


def public_log(text, eda=None):
    # The caller can only use Studio artifact references. Drop ephemeral host paths
    # in both console output and JSON-escaped diagnostics.
    targets = [(runner.ROOT, ".")]
    if eda:
        targets.append((eda, eda.name))
    for path, display in targets:
        for value in (json.dumps(str(path), ensure_ascii=False)[1:-1], str(path), path.as_posix()):
            text = text.replace(value, display)
    return text


def finish(req, result, stdout, eda=None):
    tool = TOOLS[req["tool"]]
    stdout.seek(0)
    raw = stdout.read((4 << 20) + 1)
    if len(raw) > 4 << 20:
        raise ValueError("EPRJ3 脚本输出超过 4 MiB")
    text = public_log(raw.decode("utf8", "replace"), eda)
    raw = text.encode("utf8")
    result["stdout"] = public_log(result["stdout"], eda)
    result["stderr"] = public_log(result["stderr"], eda)
    text = text.strip()
    try:
        parsed = json.loads(text)
    except ValueError:
        parsed = None
    status = verdict(tool, result["exit_code"], text, parsed, result["stderr"])
    result["status"] = status
    if status == "failed_check" and tool.name in ("pcb_route", "pcb_pour"):
        result["stderr"] = ("存在未布通的网络，请检查 failedNets 并运行 pcb_drc 和 net_compare。"
                            if tool.name == "pcb_route" else "客户端未确认所有层的铺铜填充，请检查各层 filled 和 fillErr。")
    if status == "error":
        return result
    # Publish the pipeline reports individually so both kinds of node can read
    # them without expanding a ZIP or binding a second file tool.
    if tool.name == "board_pipeline":
        for source, dest in ((".tmp/netlist-audit.json", "audit.json"), ("project-report.md", "project-report.md")):
            generated = runner.local("outputs/project/" + source)
            if generated.is_file():
                report = public_log(generated.read_text(encoding="utf8"), eda)
                generated.write_text(report, encoding="utf8", newline="\n")
                runner.local("outputs/" + dest).write_bytes(generated.read_bytes())
    for name in ("report.json", "audit.json", "build.json", "project-report.md"):
        path = runner.local("outputs/" + name)
        if path.is_file():
            path.write_text(public_log(path.read_text(encoding="utf8"), eda), encoding="utf8", newline="\n")
    if tool.name == "fix_copy" and not runner.local("outputs/design.json").exists():
        runner.local("outputs/design.json").write_bytes(runner.local("inputs/design.json").read_bytes())
    if tool.name == "design_geometry":
        if not isinstance(parsed, dict):
            raise ValueError("未取得几何信息")
        runner.local("outputs/geometry.json").write_bytes(raw)
    if tool.name == "recipe_show" and isinstance(parsed, dict) and parsed.get("design"):
        runner.local("outputs/design.json").write_text(json.dumps(parsed["design"], ensure_ascii=False), encoding="utf8")
    if len(raw) > runner.MAX_LOG and tool.name != "design_geometry":
        file = "outputs/result.json" if parsed is not None else "outputs/result.txt"
        runner.local(file).write_bytes(raw)
        if req["outputs"]:
            req["outputs"].append(file)
    if tool.mode in ("edit", "create"):
        project = runner.local(req["outputs"][0] if tool.mode == "edit" else "outputs/project")
        if len(list(project.glob("*.eprj3"))) != 1:
            if status == "ok" or tool.mode == "edit":
                raise ValueError("工程没有唯一的 EPRJ3 索引")
            # A failed build can leave a report and an empty project directory.
            req["outputs"] = [p.relative_to(runner.ROOT).as_posix()
                              for p in sorted(runner.local("outputs").iterdir()) if p.is_file()]
            if not req["outputs"]:
                return result
    return runner.collect(req, result)
