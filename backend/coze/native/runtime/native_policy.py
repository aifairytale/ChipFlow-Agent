"""Host-owned trust policy shared by the dispatcher and the local Codex adapter."""
import base64
import hashlib
import io
import json
import re
import stat
from pathlib import Path, PurePosixPath, PureWindowsPath
import zipfile

MAX_PACKAGE = 8 << 20
CLI_NAME = "lceda-pro"


def portable(name):
    if not isinstance(name, str) or not 0 < len(name) <= 512 or re.search(r'[<>:"\\|?*\x00-\x1f]', name):
        raise ValueError("请使用工作目录内的相对路径和 / 分隔符")
    for part in name.split("/"):
        if not part or part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved():
            raise ValueError("无效的 Windows 文件名")
    return name


def load_rules(path):
    rules = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(rules, dict):
        raise ValueError("Invalid runtime policy")
    validated = {}
    for digest, rule in rules.items():
        if not re.fullmatch("[0-9a-f]{64}", digest) or not isinstance(rule, dict):
            raise ValueError("Expected exact SHA-256 and rule")
        if not isinstance(rule.get("scripts"), list) or type(rule.get("eda", False)) is not bool:
            raise ValueError("Invalid script or EDA grant")
        for script in rule["scripts"]:
            if not portable(script).endswith((".js", ".mjs", ".cjs", ".py", ".ps1")):
                raise ValueError("Unsupported native script")
        packed = rule.pop("repacked_sha256", None)
        for key in ([digest, packed] if packed is not None else [digest]):
            if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key) or key in validated:
                raise ValueError("Invalid or duplicate package fingerprint")
            validated[key] = rule
    return validated


def approved(req, rules):
    data = base64.b64decode(req["archive"], validate=True)
    rule = rules.get(hashlib.sha256(data).hexdigest())
    if not rule or len(data) > MAX_PACKAGE:
        raise ValueError("本机未授权此版本的技能包，请在本机核对 ZIP 摘要和入口")
    # Resolve the actual root from the pinned archive. A caller cannot remap an
    # approved entry point onto another file in the same package.
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        roots = [i.filename[:-8] for i in z.infolist()
                 if i.filename.count("/") <= 1 and i.filename.split("/")[-1].lower() == "skill.md"]
        if roots != [req.get("root", "")]:
            raise ValueError("Skill root mismatch")
    return rule


def check_scope(req, user, space):
    if not user or not space or req.get("user") != user or req.get("space") != space:
        raise ValueError("此账号或空间未获得本机执行权限")


def validate_entry(req, rules):
    rule = approved(req, rules)
    script, args = req["script"], req.get("args") or []
    if not isinstance(script, str) or not isinstance(req.get("stdin", ""), str):
        raise ValueError("无效的脚本入口或标准输入")
    if not isinstance(args, list) or len(args) > 64 or any(not isinstance(a, str) or "\0" in a for a in args):
        raise ValueError("无效的参数列表")
    if script == CLI_NAME and rule.get("eda"):
        # Read-only native subcommands. Project writes are mediated by pinned
        # scripts in the per-invocation workspace. Never expose invoke/run here.
        if args in (["doctor"], ["--help"], ["mode", "query"]):
            return rule
        if len(args) == 2 and args[1] == "--help" and re.fullmatch("[a-z-]+", args[0]) and not args[0].startswith("-"):
            return rule
        if len(args) == 4 and args[0] == "doc" and args[1] in ("api", "format") and args[2] == "--search" and re.fullmatch(r"[\w. ]{1,100}", args[3]):
            return rule
        if len(args) == 4 and args[:3] == ["format", "validate", "--file"] and portable(args[3]).startswith("inputs/"):
            return rule
        raise ValueError("可用命令为 doctor、--help、mode query、doc api/format --search 和 format validate --file inputs/…")
    if script not in rule["scripts"]:
        raise ValueError("此脚本入口未获本机授权")
    if script.endswith(".ps1"):
        if any(arg not in ("-Doctor", "-Text", "-NoProbe") for arg in args):
            raise ValueError("仅允许检测参数 -Doctor、-Text、-NoProbe")
    if script == "scripts/eda.js" and (not args or args[0] not in
            ("doctor", "search", "pins", "netlist", "sch-drc", "screenshot", "pour", "route")):
        raise ValueError("请选择 EDA 查询、校验、导出或布线操作")
    for arg in args:
        if script == "validate.js" and arg.lstrip().startswith(("{", "[")):
            continue
        if re.search(r"(^|[=/])\.\.(/|$)|[\\:\x00-\x1f]|^/|=/", arg) or arg.split("=")[0] in (
                "--gen", "--cli", "--code", "--code-file", "--keep", "--exec", "--require", "--eval",
                "--_", "--__proto__", "--prototype", "--constructor"):
            raise ValueError("仅支持任务目录内的相对路径，不允许替换运行程序或动态加载代码")
    return rule


def stage_skill(item, dest, rules):
    """Install a single job-local skill. Never copy package config into the job root."""
    root = item.get("root", "")
    native = item.get("native", False)
    if native:
        approved(item, rules)
    dest.mkdir()
    if item.get("archive"):
        raw = base64.b64decode(item["archive"], validate=True)
        if len(raw) > MAX_PACKAGE:
            raise ValueError("Skill too large")
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if len(z.filelist) > 4096 or sum(f.file_size for f in z.filelist) > 32 << 20:
                raise ValueError("Expanded skill exceeds limits")
            for f in z.infolist():
                if f.is_dir():
                    continue
                if not f.filename.startswith(root) or stat.S_IFMT(f.external_attr >> 16) not in (0, stat.S_IFREG):
                    raise ValueError("Invalid package member")
                path = portable(f.filename[len(root):])
                parts = PurePosixPath(path.lower()).parts
                if path.lower() == "skill.md" or set(parts) & {".git", ".codex", ".agents", "node_modules", "agents.md", ".env", ".ssh"}:
                    continue
                if not native and not path.lower().endswith((".md", ".txt", ".json", ".yaml", ".yml", ".csv")):
                    continue
                file = dest / path
                file.parent.mkdir(exist_ok=True, parents=True)
                with file.open("xb") as out:
                    out.write(z.read(f))
    # Prefer edits saved by the user in Studio over the package's original frontmatter.
    desc = " ".join((item.get("description") or item["name"]).split())[:800]
    meta = "---\nname: " + json.dumps(dest.name) + "\ndescription: " + json.dumps(desc, ensure_ascii=False)
    (dest / "SKILL.md").write_text(meta + "\n---\n\n" + item["body"] + "\n", encoding="utf-8")
