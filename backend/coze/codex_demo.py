"""Register the local Codex A2A resource and create a dedicated sample draft."""
import json
import subprocess
import sys
import time
from pathlib import Path

from client import Studio
from workflow import AGENT, END, START, graph, ref


def wsl(*args):
    return subprocess.check_output(["wsl.exe", "-u", "root", "--exec", *args], text=True).strip()


def demo(space, project):
    if not space.isdigit() or not project.isdigit():
        raise ValueError("Invalid scope")
    c = Studio(space, project)
    origin = "http://" + wsl("docker", "inspect", "coze-server", "--format",
                            "{{range .NetworkSettings.Networks}}{{.Gateway}}{{end}}") + ":19094"

    def api(op, **agent):
        r = c.session.post(c.base + "chipflow/external_agents", headers={"X-ChipFlow": "A2A"},
                           json={"space": space, "op": op, "agent": agent}, timeout=45)
        obj = r.json()
        if not r.ok or "data" not in obj:
            raise ValueError(obj.get("error", "Coze session or resource unavailable"))
        return obj["data"]

    asset = next((a for a in api("list") if a["endpoint"] == origin and a["name"] == "Codex"), None)
    if not asset:
        token = wsl("cat", "/opt/ai-local/coze-studio-0.5.1/chipflow/codex.token")
        asset = api("create", endpoint=origin, name="Codex", token=token)
    api("test", id=asset["id"])
    print("Codex Agent Card verified", flush=True)
    doc = graph(resource=asset["id"])
    start, agent, end = [n for n in doc["nodes"] if n["id"] in (START, AGENT, END)]
    start["data"]["outputs"][0]["description"] = "给 Codex 的文本任务"
    agent["data"]["inputs"]["inputParameters"] = [ref(START, "input", "task")]
    end["data"]["inputs"]["inputParameters"] = [ref(AGENT, k) for k in ("text","task_id","status")]
    doc["nodes"] = [start, agent, end]
    doc["edges"] = [dict(sourceNodeID=START, targetNodeID=AGENT), dict(sourceNodeID=AGENT, targetNodeID=END)]
    state = Path(__file__).resolve().parents[2] / ".runtime" / f"codex-{space}-{project}.txt"
    if state.exists():
        wf = state.read_text().strip()
    else:
        wf = str(c.create("Codex_A2A", "独立外部 Agent 节点示例", "default_icon/default_workflow_icon.png"))
        c.save(wf, doc)
        state.write_text(wf)
    print("Workflow", wf, flush=True)
    saved = json.loads(c.call("canvas", workflow_id=wf, **c.scope)["workflow"]["schema_json"])
    if saved != doc:
        raise RuntimeError("Sample has changed. Refusing to run a modified workflow.")
    execution = str(c.run(wf, {"input":"Reply with exactly CODEX_A2A_OK. Do not use tools."}))
    print("Execution", execution, flush=True)
    for _ in range(320):
        result = c.process(wf, execution)
        if result.get("executeStatus") in (2,3,4,5,6):
            for n in result.get("nodeResults",[]):
                print(n.get("nodeId"),n.get("nodeStatus"),str(n.get("errorInfo"))[:210])
            if result["executeStatus"] != 2 or "CODEX_A2A_OK" not in json.dumps(result):
                raise RuntimeError("Codex response check failed")
            print("CODEX_A2A_OK")
            return
        time.sleep(2)
    raise TimeoutError


if __name__ == "__main__":
    demo(*sys.argv[1:])