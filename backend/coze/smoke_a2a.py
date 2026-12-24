"""Exercise an existing loopback test resource through a disposable draft."""
import json
import sys
import time
import uuid

from client import Studio
from workflow import AGENT, END, START, graph, ref


def smoke(space, project):
    c = Studio(space, project)
    res = c.session.post(c.base + "chipflow/external_agents", headers={"X-ChipFlow": "A2A"},
                         json={"space": space, "op": "list"}, timeout=15)
    res.raise_for_status()
    asset, = [a for a in res.json()["data"] if a["endpoint"] == "http://127.0.0.1:19093"
              and a["name"] == "ChipFlow A2A Smoke" and not a["auth"]]
    doc = graph(resource=asset["id"])
    start, agent, end = [n for n in doc["nodes"] if n["id"] in (START, AGENT, END)]
    agent["data"]["inputs"]["inputParameters"] = [ref(START, "input", "task")]
    end["data"]["inputs"]["inputParameters"] = [ref(AGENT, "text")]
    doc["nodes"] = [start, agent, end]
    doc["edges"] = [dict(sourceNodeID=START, targetNodeID=AGENT), dict(sourceNodeID=AGENT, targetNodeID=END)]
    name = "A2A_test_" + uuid.uuid4().hex[:8]
    wf = str(c.create(name, "Disposable local test", "default_icon/default_workflow_icon.png"))
    print("Test draft", wf, flush=True)
    try:
        c.save(wf, doc)
        execution = str(c.run(wf, {"input": "smoke"}))
        for _ in range(45):
            result = c.process(wf, execution)
            if result.get("executeStatus") in (2, 3, 4, 5, 6):
                for n in result.get("nodeResults", []):
                    print(n.get("nodeId"), n.get("nodeType"), n.get("nodeStatus"), str(n.get("errorInfo"))[:250])
                assert result["executeStatus"] == 2 and "A2A_TEST_OK" in json.dumps(result)
                print("A2A_TEST_OK")
                return
            time.sleep(1)
        raise TimeoutError
    finally:
        c.call("delete", space_id=space, workflow_id=wf)
        print("Removed test draft", wf)


if __name__ == "__main__":
    smoke(*sys.argv[1:])