"""Independently check a Coze debug execution against its stored candidate and evidence."""

import argparse
import csv
import hashlib
import json
import re
from collections import Counter

from agent import ROOT, RUNTIME


def require(value, message):
    if not value:
        raise ValueError(message)


def hash_bytes(data):
    return hashlib.sha256(data).hexdigest()


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def badge_checks(design):
    parts = {p["id"]: p for p in design["parts"]}
    require(len(parts) == len(design["parts"]), "duplicate reference")
    require(abs(design["board"]["width"] * 0.0254 - 96.5) < 0.0001, "width")
    require(abs(design["board"]["height"] * 0.0254 - 49.5) < 0.0001, "height")
    require(design["board"]["layers"] == 4, "four layers")
    mcu = parts["U1"]["pins"]
    require(parts["U1"]["ic"] == "CH32V203C8T6", "MCU")
    require(parts["U4"]["ic"] == "LSM6DS3TR-C", "IMU")
    for pin, net in {
        "14": "CS",
        "15": "SCK",
        "16": "MISO",
        "17": "MOSI",
        "21": "SCL2",
        "22": "SDA2",
        "32": "USB_DM",
        "33": "USB_DP",
        "34": "SWDIO",
        "37": "SWCLK",
    }.items():
        require(mcu[pin] == net, "unexpected interface " + net)
    require(
        any((mcu[scl], mcu[sda]) == ("SCL1", "SDA1") for scl, sda in [("42", "43"), ("45", "46")]),
        "I2C1",
    )
    require(
        all(
            parts["R" + str(i)]["pins"] == {"1": net, "2": "V5"}
            for i, net in enumerate(["SCL1", "SDA1", "SCL2", "SDA2"], 1)
        ),
        "pullups",
    )
    for index, prefix in enumerate(("L", "R"), 1):
        chip = parts["U" + str(index + 1)]
        require(chip["ic"].startswith("HT16K33A"), "driver type")
        require(
            chip["pins"]["26"] == "SCL" + str(index) and chip["pins"]["27"] == "SDA" + str(index),
            "driver bus",
        )
        for x in range(16):
            for y in range(8):
                ref = "D" + str(y * 32 + (index - 1) * 16 + x + 1)
                require(
                    parts[ref]["pins"] == {"1": prefix + "C" + str(y), "2": prefix + "R" + str(x)}, ref
                )
                require(chip["pins"][str(2 + y)] == parts[ref]["pins"]["1"], "COM wiring")
                require(chip["pins"][str(25 - x)] == parts[ref]["pins"]["2"], "ROW wiring")
    require(sum(bool(re.fullmatch(r"D\d+", k)) for k in parts) == 256, "matrix size")


def check_execution(execution, make_bundle=False, stock_execution=None, reopen=False):
    require(execution.isdigit(), "invalid execution ID")
    record = load(RUNTIME / ("execution-" + execution + ".json"))
    require(record["executeStatus"] == 2, "Coze execution failed")
    nodes = record["nodeResults"]
    require(
        [n["NodeType"] for n in nodes] == ["Start", "LLM", "Code", "ExternalAgent", "Code", "End"],
        "wrong node types",
    )
    require(all(n["nodeStatus"] == 3 and not n.get("errorInfo") for n in nodes), "node error")
    output = json.loads(nodes[-1]["output"])
    task = output["task_id"]
    require(re.fullmatch("[a-f0-9]{32}", task), "invalid task ID")
    folder = RUNTIME / "runs" / task
    manifest = load(folder / "manifest.json")
    require(manifest["id"] == task and manifest["agent"] == output["agent"], "wrong task or agent")
    require(
        output["status"] == "needs_human" and manifest["status"] == "input-required", "review missing"
    )
    require(json.loads(output["artifacts"]) == manifest["artifacts"], "artifact references")
    for ref in manifest["artifacts"]:
        path = (ROOT / ref).resolve()
        require(path.is_relative_to(folder.resolve()) and path.is_file(), "missing or invalid reference")
    for relative, expected in manifest["sha256"].items():
        path = (folder / relative).resolve()
        require(
            path.is_relative_to(folder.resolve()) and hash_bytes(path.read_bytes()) == expected,
            "digest " + relative,
        )
    raw = json.loads(nodes[0]["output"])["input"]
    stock = load(folder / "stock.json")
    require(load(folder / "requirements.json")["input"] == raw, "spec drift")
    require(
        hash_bytes(raw.strip().encode()) == stock["input_hash"] == manifest["input_hash"], "input digest"
    )
    require(json.loads(json.loads(nodes[2]["output"])["inventory"]) == stock, "stock drift")
    facts = manifest["eda"]
    require(json.loads(output["evidence"])["eda"] == facts, "report drift")
    require(facts.get("generated") and facts.get("plan_passed"), "project not built")
    design = load(folder / "design.json")
    require(facts["design_sha256"] == manifest["sha256"]["design.json"], "source changed")
    require(all(re.fullmatch("C[0-9]{3,11}", p["lcsc"]) for p in design["parts"]), "missing LCSC number")
    require(len(design["parts"]) == facts["parts"] == facts["footprints"], "component counts")
    require(
        facts["post_sync_netcheck"] and facts["netlist_match"] and facts["schematic_matches_design"],
        "netlist diff",
    )
    require(facts["pcb_client_drc"] in ("failed", "passed"), "missing client DRC result")
    require(len(facts["saved_layers"]) == design["board"]["layers"], "copper layer count")
    report = load(folder / "build-report.json")
    after = load(folder / "netcheck.json")
    pcb = load(folder / "pcb-check.json")
    require(
        after["match"] and after["summary"]["schematic"] == facts["net_counts"], "post-sync mismatch"
    )
    require(report["schDrc"]["counts"] == facts["sch_drc_counts"], "schematic DRC mismatch")
    require(
        pcb["result"]["state"] == facts["pcb_client_drc"] and pcb["persisted"] == facts["saved_layers"],
        "client DRC mismatch",
    )
    if stock["badge"]:
        badge_checks(design)
        require(
            {r["id"]: r["name"] for r in facts["saved_layers"] if r["id"] in (15, 16)}
            == {15: "In1 GND", 16: "In2 5V"},
            "inner layer names",
        )
    with (folder / "bom.csv").open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    require(
        Counter(p["lcsc"] for p in design["parts"]) == {r["LCSC"]: int(r["Qty"]) for r in rows},
        "BOM drift",
    )
    shortages = []
    unknown = []
    for row in rows:
        selection = stock["roles"][row["Role"]]
        info = next(c for c in selection["candidates"] if c["code"] == row["LCSC"])
        available = info["available"] == "in" and info["stock"] >= int(row["Qty"])
        require(available == (row["Review"] == "review"), "stock gate mismatch")
        if not available:
            if any(c["stock"] is None for c in selection["candidates"]):
                unknown.append(row["LCSC"])
            else:
                shortages.append(row["LCSC"])
    if make_bundle or reopen:
        from review_bundle import bundle

        print(bundle(folder, manifest, stock, report, stock_execution, reopen))
    print(
        json.dumps(
            dict(
                execution=execution,
                task=task,
                parts=facts["parts"],
                shortages=shortages,
                unknown=unknown,
                netlist=facts["net_counts"],
                erc=facts["erc_errors"],
                lint=facts["lint_errors"],
                sch_drc=facts["sch_drc_counts"],
                pcb_drc=facts["pcb_client_drc"],
                groups=facts["pcb_drc_groups"],
                agent=output["agent"],
                review=output["status"],
            ),
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("execution")
    parser.add_argument("--bundle", action="store_true", help="write a local review ZIP and verify it")
    parser.add_argument("--stock-execution", help="include a separate stock-only execution in the ZIP")
    parser.add_argument(
        "--reopen", action="store_true", help="bundle, extract and check in a new lceda-pro session"
    )
    opts = parser.parse_args()
    check_execution(opts.execution, opts.bundle, opts.stock_execution, opts.reopen)
