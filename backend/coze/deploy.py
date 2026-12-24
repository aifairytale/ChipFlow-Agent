"""Create a dedicated project draft, inspect it, or run a real Coze integration test."""

import argparse
import json
import time
from pathlib import Path

from client import Studio
from workflow import DESC, END, NAME, STOCK, graph

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / ".runtime"


def record(name, value):
    path = RUNTIME / name
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def monitor(client, wf, execution):
    last = None
    deadline = time.monotonic() + 1650
    while time.monotonic() < deadline:
        data = client.process(wf, execution)
        result = data.get("nodeResults") or []
        state = data.get("executeStatus")
        progress = [(r.get("nodeId"), r.get("nodeStatus")) for r in result]
        if (state, progress) != last:
            print("Coze", state, progress, flush=True)
            last = (state, progress)
        if state in (2, 3, 4, 5, 6):
            record("execution-" + execution + ".json", data)
            outcome = None
            for item in result:
                if item.get("errorInfo"):
                    print(str(item["errorInfo"])[:240])
                if str(item.get("nodeId")) == END and item.get("output"):
                    out = json.loads(item["output"])
                    outcome = out.get("status")
                    print({k: out[k] for k in ("status", "task_id", "text") if k in out})
            if state != 2:
                raise SystemExit("Coze test did not succeed")
            if outcome != "completed":
                raise SystemExit("Coze returned a failed or missing task outcome")
            return
        if state is None:
            print("Unexpected fields", list(data))
            raise SystemExit(1)
        time.sleep(3)
    raise SystemExit("Test is still pending. Inspect it by execution ID.")


def recheck(client, wf, task):
    """Re-run only the stock node against the original BOM. Never mutate the source task."""
    import csv
    import hashlib
    import re

    if not task or not re.fullmatch("[a-f0-9]{32}", task):
        raise ValueError("Expected an existing --task ID")
    folder = RUNTIME / "runs" / task
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf8"))
    if manifest.get("id") != task:
        raise ValueError("Mismatched local candidate")
    for name in ("requirements.json", "design.json", "bom.csv"):
        if hashlib.sha256((folder / name).read_bytes()).hexdigest() != manifest["sha256"][name]:
            raise ValueError("Candidate source changed " + name)
    raw = json.loads((folder / "requirements.json").read_text(encoding="utf8"))["input"]
    execution = str(
        client.call(
            "nodeDebug", workflow_id=wf, node_id=STOCK, input={"input": raw}, batch={}, **client.scope
        )["execute_id"]
    )
    if not execution.isdigit():
        raise ValueError("Invalid execution ID")
    print("Stock-only execution", execution, flush=True)
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        data = client.process(wf, execution)
        if data.get("executeStatus") == 2:
            node = next(r for r in data["nodeResults"] if str(r["nodeId"]) == STOCK)
            if node.get("errorInfo") or node["nodeStatus"] != 3:
                raise RuntimeError("Stock node failed")
            inventory = json.loads(json.loads(node["output"])["inventory"])
            break
        if data.get("executeStatus") != 1:
            raise RuntimeError("Stock-only execution failed, see node log")
        time.sleep(2)
    else:
        raise TimeoutError("Inventory query pending")
    if inventory["input_hash"] != manifest["input_hash"]:
        raise ValueError("Input digest mismatch")
    results = {}
    with (folder / "bom.csv").open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            role, code, qty = row["Role"], row["LCSC"], int(row["Qty"])
            item = next(
                (c for c in inventory["roles"].get(role, {}).get("candidates", []) if c["code"] == code),
                {},
            )
            available = item.get("stock")
            status = "unknown" if available is None else "enough" if available >= qty else "insufficient"
            results[role] = dict(
                code=code,
                qty=qty,
                stock=available,
                status=status,
                checked_at=item.get("checked_at"),
                cached=item.get("cached", False),
            )
    out = RUNTIME / "reviews"
    out.mkdir(exist_ok=True)
    snapshot = dict(
        task=task,
        execution=execution,
        design_sha256=manifest["sha256"]["design.json"],
        rows=results,
        inventory=inventory,
    )
    path = out / f"stock-{task}-{execution}.json"
    path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    print(path)
    print({k: v["status"] for k, v in results.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["save", "inspect", "run", "status", "stock"])
    parser.add_argument("--space", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--model", default="100002")
    parser.add_argument("--model-name", default="DeepSeek Flash")
    parser.add_argument("--resource")
    parser.add_argument("--input", type=Path, default=ROOT / "backend/fixtures/badge.txt")
    parser.add_argument("--execution")
    parser.add_argument("--task")
    opts = parser.parse_args()
    if not all(s.isdigit() for s in (opts.space, opts.project)):
        parser.error("Invalid scope")
    if opts.action == "save":
        import re
        if not re.fullmatch("[0-9a-f]{32}", opts.resource or ""):
            parser.error("Provide --resource with the A2A resource ID")
    RUNTIME.mkdir(exist_ok=True)
    state = RUNTIME / f"a2a-draft-{opts.space}-{opts.project}.txt"
    client = Studio(opts.space, opts.project)
    if state.exists():
        wf = state.read_text().strip()
    elif opts.action == "save":
        wf = str(client.create(NAME, DESC, "default_icon/default_workflow_icon.png"))
        state.write_text(wf)
        print("New draft", wf, flush=True)
    else:
        parser.error("Use save to create a new draft first.")
    info = client.detail(wf)[0]
    if (info["name"], info["space_id"], info["project_id"], info["workflow_id"]) != (
        NAME,
        opts.space,
        opts.project,
        wf,
    ):
        raise ValueError("Refusing to modify a different workflow")
    print(
        f"http://127.0.0.1:8888/space/{opts.space}/project-ide/{opts.project}/workflow/{wf}", flush=True
    )
    if opts.action == "stock":
        recheck(client, wf, opts.task)
        return
    if opts.action == "save":
        canvas = graph(opts.model, opts.model_name, opts.resource)
        backup = client.call("canvas", workflow_id=wf, **client.scope)
        record("before-" + wf + "-" + str(time.time_ns()) + ".json", backup)
        client.save(wf, canvas)
        print("Draft saved", flush=True)
    if opts.action in ("save", "inspect"):
        data = client.call("canvas", workflow_id=wf, **client.scope)
        record("canvas-" + wf + ".json", data)
        schema = data["workflow"]["schema_json"]
        if isinstance(schema, str):
            obj = json.loads(schema)
            print("Nodes", [(n["id"], n["type"]) for n in obj["nodes"]], "edges", len(obj["edges"]))
            if opts.action == "save" and obj != canvas:
                raise ValueError("Stored draft differs from the submitted graph")
        else:
            print("Canvas keys", list(data))
    else:
        if opts.action == "run":
            inputs = dict(input=opts.input.read_text(encoding="utf-8-sig").strip())
            execution = str(client.run(wf, inputs))
        else:
            execution = opts.execution
        if not execution or not execution.isdigit():
            parser.error("Expected a numeric execution ID")
        print("Execution", execution, flush=True)
        monitor(client, wf, execution)


if __name__ == "__main__":
    main()
