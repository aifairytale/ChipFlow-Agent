"""Shared CLI vocabulary. The manifest is data, never a source of shell text."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROWS = json.loads((HERE / "cli_tools.json").read_text(encoding="utf8"))
TOOLS = {row["name"]: row for row in ROWS}
HELP = [row["cmd"] for row in ROWS if not row["cmd"].startswith(("-", "scripts/"))]
DETECTOR = HERE.parents[3] / "upstream/easyeda/easyeda-cli-skill/scripts/detect-easyeda-cli.ps1"
# Pinned independently of the uploaded Skill. Normalize checkout line endings.
DETECTOR_SHA256 = "07b6adef510c677bc4cb5d8cfce0142e8ec1b93c9134b533821c2a9b99873ec3"


def parameter(spec):
    kind, description = spec.split("|", 1)
    return dict(type=kind.rstrip("!"), description=description), kind.endswith("!")


def usage(row):
    if row["name"] == "cli_detect":
        return "detect-easyeda-cli.ps1 [-Doctor] [-NoProbe] [-TimeoutSec] [-Text] / detect-easyeda-cli.sh [--doctor] [--no-probe] [--timeout] [--text]"
    cmd = row["cmd"]
    if cmd == "--help":
        cmd = "[command] --help"
    elif cmd == "--search":
        cmd += " <query>"
    else:
        for name, spec in row["params"].items():
            flag = "--" + name.replace("_", "-")
            cmd += " " + (flag if parameter(spec)[1] else "[" + flag + "]")
    return f"lceda-pro {cmd} / easyeda-pro {cmd}"


def schema(row):
    props, required = {}, []
    for key, spec in row["params"].items():
        props[key], mandatory = parameter(spec)
        if mandatory:
            required.append(key)
    if "target" in props:
        props["target"]["enum"] = ["offline", "half_offline"]
    if "command" in props:
        props["command"]["enum"] = HELP
    result = dict(type="object", properties=props, additionalProperties=False)
    if required:
        result["required"] = required
    return result
