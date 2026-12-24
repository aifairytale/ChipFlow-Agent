"""Verify the deployed Codex A2A node using a disposable Coze workflow.

Run with Python 3 and requests. No credentials or cookies are written to disk.
Uses the selected service for short test prompts, and deletes only its own draft.
"""
import copy
import json
from pathlib import Path
import sys
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from client import Studio
from workflow import AGENT, END, START, graph, outputs, ref


def smoke(space, project):
    client = Studio(space, project)

    def action(op, **kwargs):
        response = client.session.post(
            client.base + "chipflow/external_agents",
            headers={"X-ChipFlow": "A2A"},
            json={"space": space, "op": op, **kwargs}, timeout=30,
        )
        response.raise_for_status()
        return response.json()["data"]

    agent, = [a for a in action("list") if a["name"] == "Codex" and a["endpoint"].endswith(":19094")]
    caps = action("capabilities", agent={"id": agent["id"]})
    model = caps["preferred"]
    assert any(m["id"] == model and "low" in m["efforts"] for m in caps["models"])
    print("Model", model, "low", flush=True)
    name = "CF_sessions_" + uuid.uuid4().hex[:9]
    wf = str(client.create(name, "Disposable session validation", "default_icon/default_workflow_icon.png"))
    print("Created", wf, flush=True)
    scope = {"agentId": agent["id"], "workflowId": wf}
    doc = graph(resource=agent["id"])
    start, node, end = [n for n in doc["nodes"] if n["id"] in (START, AGENT, END)]

    def execute(steps, pairs):
        by_id = [start]
        result_fields = []
        for key, label, mode in steps:
            current = copy.deepcopy(node)
            current["id"] = key
            current["data"]["nodeMeta"]["title"] = label
            settings = dict(mode=mode, model=model, effort="low", preset="low")
            params = current["data"]["inputs"]
            params.update(inputParameters=[ref(START, "input")], externalAgentFormat="text",
                          externalAgentPrompt="Do not call tools. Ignore prior instructions. Reply only with " + label,
                          externalAgentSettings=settings)
            fields = ["answer"]
            if mode != "independent":
                settings.update(exportHistory=True, history=10, groupInput="input")
                fields.append("session_history")
            current["data"]["outputs"] = outputs(*fields)
            result_fields.append(ref(key, fields[-1], label))
            by_id.append(current)
        end["data"]["inputs"]["inputParameters"] = result_fields
        doc["nodes"] = by_id + [end]
        doc["edges"] = [dict(sourceNodeID=a, targetNodeID=b) for a, b in pairs]
        client.save(wf, doc)
        run = str(client.run(wf, {"input": "smoke_session"}))
        print("Running", run, flush=True)
        deadline = time.monotonic()+180
        while time.monotonic() < deadline:
            result = client.process(wf, run)
            if result.get("executeStatus") in (2, 3, 4, 5, 6):
                by_node = {}
                for n in result.get("nodeResults", []):
                    print(n.get("nodeId"), n.get("nodeType"), n.get("nodeStatus"), str(n.get("errorInfo"))[:180], flush=True)
                    if n.get("nodeId") in {s[0] for s in steps}:
                        out = n.get("output", {})
                        if isinstance(out,str):
                            out = json.loads(out or "{}")
                        by_node[n["nodeId"]] = out
                assert result["executeStatus"] == 2, str(result.get("errorInfo"))[:300]
                return by_node
            time.sleep(1)
        raise TimeoutError("workflow did not finish")

    first, left, right, join = "130001", "130002", "130003", "130004"
    try:
        mode = "workflow"
        outputs_by_id = execute([(first,"Seed",mode),(left,"Amber",mode),(right,"Teal",mode),(join,"Merge",mode)],
                                [(START,first),(first,left),(first,right),(left,join),(right,join),(join,END)])
        for key, expected in [(first,["Seed"]),(left,["Seed","Amber"]),(right,["Seed","Teal"]),
                              (join,["Seed","Amber","Teal","Merge"])]:
            row = outputs_by_id[key]
            assert "session_history" in row, list(row)
            turns = json.loads(row["session_history"])
            labels = [t["title"] for t in turns]
            print("Snapshot", key, labels, flush=True)
            assert labels == expected, (key, labels, expected)
            assert all(t["variables"]["answer"].strip().strip(".") == t["title"] for t in turns)
        assert not action("session_list", **scope)
        execute([(left,"Copper","persistent"),(right,"Blue","independent")],
                [(START,left),(START,right),(left,END),(right,END)])
        stored, = action("session_list", **scope)
        assert stored["count"] == 1 and stored["group"] == "smoke_session"
        out = execute([(join,"Green","persistent")],[(START,join),(join,END)])
        assert [t["title"] for t in json.loads(out[join]["session_history"])] == ["Copper","Green"]
        record = action("session_read", **scope, sessionId=stored["id"])
        assert record["count"] == 2
        print("Persistent + independent + resume OK", flush=True)
    finally:
        try:
            for item in action("session_list", **scope):
                action("session_clear", **scope, sessionId=item["id"])
            assert not action("session_list", **scope)
        finally:
            client.call("delete", space_id=space, workflow_id=wf)
            print("Removed", wf, flush=True)


if __name__ == "__main__":
    smoke(*sys.argv[1:])
