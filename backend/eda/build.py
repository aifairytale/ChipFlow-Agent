"""Run the official EasyEDA skill. Never ignore a gate or pass arbitrary model options."""

import csv
import hashlib
import json
import re
import time
from collections import Counter

from agent import ROOT, RUNTIME, SKILL, JobError, dump, read, tool

from . import badge, circuit

CODE = re.compile("C[0-9]{3,11}")
SHAPES = {
    "MCU": "CH32V203C8T6",
    "IMU": "LSM6DS3TR-C",
    "DRIVER": "HT16K33A",
    "LDO": "ME6211C33",
    "XTAL": "NX3225GA-12MHZ",
    "USB": "TYPE-C-31-M-12",
}


def digest(b):
    return hashlib.sha256(b).hexdigest()


def requests_for(stock):
    result = []
    for key, spec in stock["roles"].items():
        # An empty selection is deliberately retained in the evidence. Only a
        # draft can reference the requested footprint when no stock is verified.
        code = spec["selected"] or spec["candidates"][0]["code"]
        if not re.fullmatch("[A-Z0-9_]{2,16}", key) or not CODE.fullmatch(code):
            raise JobError("非法器件请求")
        if code not in [c["code"] for c in spec["candidates"]]:
            raise JobError("料号与证据不匹配")
        result.append(dict(key=key, lcsc=code))
    if len(result) > 32:
        raise JobError("超出本次查询的器件种数")
    return result


def validate(rows, requests):
    parts = {p["key"]: p for p in rows}
    if len(rows) != len(requests) or len(parts) != len(requests):
        raise JobError("EDA 库查询未完整返回")
    for req in requests:
        key = req["key"]
        part = parts.get(key)
        if (
            not part
            or part.get("supplierId") != req["lcsc"]
            or not part.get("symbol", {}).get("pins")
            or not part.get("footprint", {}).get("pads")
        ):
            raise JobError("EDA 库料号、符号或封装与预期不符 " + key)
        if key in SHAPES and not part["name"].upper().startswith(SHAPES[key]):
            raise JobError("EDA 型号不匹配 " + key)
    return parts


def resolve(stock, folder, cancel, deadline):
    requests = requests_for(stock)
    if not requests:
        return {}, "no-library-input"
    payload = json.dumps(requests, sort_keys=True)
    cache = RUNTIME / "library"
    cache.mkdir(exist_ok=True, parents=True)
    path = cache / (digest(payload.encode() + (ROOT / "backend/eda/resolve.cjs").read_bytes()) + ".json")
    if path.is_file() and 0 <= time.time() - path.stat().st_mtime < 3600:
        rows = read(path, 8 * 1024**2)
        source = "lceda-pro/cache<=1h"
    else:
        _, out = tool(
            ["node", ROOT / "backend/eda/resolve.cjs"], folder, "library", cancel, deadline, 160, payload
        )
        rows = read(out, 8 * 1024**2)
        validate(rows, requests)
        dump(path, rows)
        source = "lceda-pro/live"
    devices = validate(rows, requests)
    dump(folder / "library.json", rows)
    return devices, source


def write_bom(folder, devices, components, stock):
    missing = []
    with (folder / "bom.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            ("Role", "Model", "LCSC", "Package", "Qty", "Refs", "ReportedStock", "Scope", "Review")
        )
        for key, qty in Counter(components.values()).items():
            role = stock["roles"][key]
            if stock["badge"] and role["qty"] != qty:
                raise JobError("候选用量与清单不符 " + key)
            d = devices[key]
            info = next(c for c in role["candidates"] if c["code"] == d["supplierId"])
            ok = (
                info["available"] == "in"
                and (info["stock"] or 0) >= qty
                and role["selected"] == d["supplierId"]
            )
            if not ok:
                missing.append(f"{key} {d['supplierId']} × {qty} 仅作设计候选，贴片库存未满足或未知")
            writer.writerow(
                [
                    key,
                    d["name"],
                    d["supplierId"],
                    d["footprintName"],
                    qty,
                    " ".join(x for x, k in components.items() if k == key),
                    info["stock"],
                    stock["scope"],
                    "review" if ok else "blocked",
                ]
            )
    return missing


def summarize(report):
    return dict(
        erc_errors=len(report.get("erc", {}).get("errors", [])),
        lint_errors=report.get("lint", {}).get("errors"),
        lint_warnings=report.get("lint", {}).get("warnings"),
        erc_warnings=len(report.get("erc", {}).get("warnings", [])),
        netlist_match=report.get("netcheck", {}).get("match"),
        schematic_matches_design=report.get("audit", {}).get("ok"),
        sch_drc_counts=report.get("schDrc", {}).get("counts"),
        skill_drc_errors=report.get("drc", {}).get("errors"),
        unfinished_nets=report.get("pcb", {}).get("rats"),
    )


def create(folder, stock, devices, decision, cancel, deadline, facts, issues):
    if stock["badge"] and decision["i2c1"] != "unresolved":
        d, components = badge.design(devices, decision["i2c1"])
        facts["stack_intent"] = ["L1 signal", "In1 GND", "In2 V5", "L4 signal"]
        facts["i2c1"] = decision["i2c1"]
        issues.append(
            "5V 开漏耐压、LED 峰值电流与 USB 电流预算、晶振负载、按键内部连通须对照手册与实物复核"
        )
    elif not stock["badge"] and decision.get("circuit"):
        try:
            d, components = circuit.design(devices, decision["circuit"])
        except (TypeError, ValueError, KeyError, IndexError):
            issues.append("Agent 草案中的位号、库件、引脚、尺寸或坐标校验未通过，保留评审")
            return
    else:
        issues.append("缺少可验证的器件或网络决策，本次仅提交方案评审")
        return
    issues.extend(write_bom(folder, devices, components, stock))
    src = folder / "design.json"
    dump(src, d)
    facts.update(
        design_sha256=digest(src.read_bytes()),
        parts=len(components),
        required_per_board=dict(Counter(components.values())),
        sheets=d["sheets"],
        library_types=len(set(components.values())),
        layers=d["board"]["layers"],
        routed_segments=len(d["pcb"]["tracks"]),
        pcb_client_drc="not_run",
    )
    dest = folder / "easyeda"
    report = folder / "build-report.json"
    cmd = ["node", SKILL / "scripts/build.js", "--design", src, "--dir", dest]
    rc, _ = tool([*cmd, "--plan"], folder, "plan", cancel, deadline, 100, optional=True)
    facts["plan_passed"] = rc == 0
    if rc:
        raise JobError("官方构建预检未通过，请查看 plan.stderr")
    rc, _ = tool([*cmd, "--report", report], folder, "build", cancel, deadline, 680, optional=True)
    facts["build_exit"] = rc
    project = dest / (d["name"] + ".eprj3")
    files = [project, *dest.rglob("*.esch2"), *dest.rglob("*.epcb2")]
    facts["generated"] = (
        project.is_file()
        and len(list(dest.rglob("*.esch2"))) == d["sheets"]
        and len(list(dest.rglob("*.epcb2"))) == 1
        and all(f.stat().st_size for f in files)
    )
    if not facts["generated"] or not report.is_file():
        raise JobError("EDA 构建中断或未返回完整报告，不能作为成功候选")
    facts.update(summarize(read(report, 64 * 1024**2)))
    if rc:
        issues.append("官方构建检查返回非零，打开 build-report.json 查看未通过项")
    if facts["netlist_match"] is not True or facts["schematic_matches_design"] is not True:
        issues.append("设计、原理图和 PCB 网表一致性未通过或没有完整证据")
    issues.append("PCB 尚未布线和铺铜，禁止生产")
    postcheck(folder, stock["badge"], cancel, deadline, facts, issues)


def postcheck(folder, is_badge, cancel, deadline, facts, issues):
    rc, stdout = tool(
        [
            "node",
            ROOT / "backend/eda/pcbcheck.cjs",
            str(facts["layers"]),
            "badge" if is_badge else "generic",
        ],
        folder,
        "pcb",
        cancel,
        deadline,
        200,
        optional=True,
    )
    if rc:
        issues.append("嘉立创客户端 PCB 复检执行失败，请检查 pcb.stderr")
        facts["pcb_client_drc"] = "incomplete"
    else:
        client = read(stdout, 24 * 1024**2)
        dump(folder / "pcb-check.json", client)
        result = client["result"]
        layers = client["persisted"]
        facts.update(
            cli_version=client["version"],
            pcb_client_drc=result.get("state", "incomplete"),
            pcb_drc_items=result.get("totalCount"),
            pcb_drc_types=Counter(v["errorType"] for v in result.get("violations", [])),
            pcb_drc_groups={
                item["name"]: item["count"] for item in result.get("groups", []) if item["count"]
            },
            saved_layers=layers,
            footprints=client["footprints"],
        )
        expected = [1, 2, 15, 16] if facts["layers"] == 4 else [1, 2]
        if (
            not client.get("saved")
            or not client.get("synced")
            or sorted(item["id"] for item in layers) != expected
            or client["footprints"] != facts["parts"]
        ):
            issues.append("客户端回读与层数、器件总数或同步要求不符")
        if facts["pcb_client_drc"] != "passed" or facts["pcb_drc_items"] != 0:
            issues.append("客户端 PCB DRC 未通过，以 pcb-check.json 为准")
    rc, after = tool(
        [
            "node",
            SKILL / "scripts/netcheck.js",
            "--design",
            folder / "design.json",
            "--dir",
            folder / "easyeda",
            "--json",
        ],
        folder,
        "netcheck",
        cancel,
        deadline,
        55,
        optional=True,
    )
    facts["post_sync_netcheck"] = False
    if after.stat().st_size:
        report = read(after, 4 * 1024**2)
        dump(folder / "netcheck.json", report)
        facts["post_sync_netcheck"] = rc == 0 and report["match"]
        facts["net_counts"] = report["summary"]["schematic"]
    if not facts["post_sync_netcheck"]:
        issues.append("同步后的网表检查未通过")
