"""Exercise a local Studio with its existing resources and a disposable draft.
No resource or user workflow is modified. Uses the selected provider for node tests.
"""
import argparse
import json
from pathlib import Path
import sys
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from client import Studio
from workflow import AGENT, END, MODEL, START, graph, outputs, ref, literal

DESIGN = dict(name="cf-plan", parts=[dict(id="U1", ic="STM32F103C8T6", lcsc="C8734", pins={}, autoNC=True)],
              sch=dict(place={"U1":[900,800,0]}, wires=[]))
ARGS = ["--plan", "--design", "inputs/device.json", "--dir", "outputs/test", "--schematic-only"]


def action(client, op, **kwargs):
    response = client.session.post(
        client.base+"chipflow/external_agents", headers={"X-ChipFlow":"A2A"},
        json={"space":client.scope["space_id"], "op":op, **kwargs}, timeout=660)
    if not response.ok:
        raise RuntimeError(response.json().get("error", "Studio error"))
    return response.json()["data"]


def run_node(client, resource, skill, kind, prompt, model, effort):
    doc = graph(model=model, resource=resource)
    key = MODEL if kind=="llm" else AGENT
    start,node,end = [n for n in doc["nodes"] if n["id"] in (START,key,END)]
    doc["nodes"]=[start,node,end]
    doc["edges"]=[dict(sourceNodeID=START,targetNodeID=key),dict(sourceNodeID=key,targetNodeID=END)]
    params = node["data"]["inputs"]
    params.update(inputParameters=[ref(START,"input")],skillIds=[skill])
    params["settingOnError"]["timeoutMs"] = 300000
    if key==AGENT:
        params.update(externalAgentFormat="text",externalAgentPrompt="{{input}}",externalAgentSettings=effort)
    else:
        cfg = {"systemPrompt":"Execute the requested test with the provided tools and report actual output only.",
               "prompt":"{{input}}", "responseFormat":0, "maxTokens":4096}
        params["llmParam"]=[p for p in params["llmParam"] if p["name"] not in cfg]+[literal(k,v) for k,v in cfg.items()]
    node["data"]["outputs"]=outputs("answer")
    end["data"]["inputs"]["inputParameters"]=[ref(key,"answer")]
    wf = str(client.create("CF_Win_"+uuid.uuid4().hex[:8],"Local runtime verification","default_icon/default_workflow_icon.png"))
    print("Created test draft",wf,flush=True)
    try:
        client.save(wf,doc)
        run = str(client.run(wf,{"input":prompt}))
        deadline = time.monotonic()+375
        print("Execution",run,flush=True)
        while time.monotonic()<deadline:
            result = client.process(wf,run)
            if result.get("executeStatus") in (2,3,4,5,6):
                for n in result.get("nodeResults",[]):
                    if n.get("nodeId")==key:
                        out = n.get("output",{})
                        if isinstance(out,str):
                            out=json.loads(out or "{}")
                        if n.get("errorInfo"): print(str(n["errorInfo"])[:320])
                        print(kind, str(out.get("answer",""))[:650],flush=True)
                        if result["executeStatus"]==2:
                            return out["answer"]
                raise RuntimeError(str(result.get("errorInfo"))[:400])
            time.sleep(2)
        raise TimeoutError("Workflow did not finish")
    finally:
        client.call("delete",space_id=client.scope["space_id"],workflow_id=wf)
        print("Removed test draft",wf,flush=True)


def smoke(client, mode, model):
    skills={s["name"]:s for s in action(client, "skill_list") if s["name"].startswith("easyeda-")}
    for name, row in skills.items():
        print(name, row.get("sha256","")[:12], len(row.get("native_entries",[])),row.get("native_run"))
    if mode=="list":return
    row = skills["easyeda-eprj3"]
    assert row["native_run"]
    s = {"id":row["id"]}
    if mode=="scripts":
        env=action(client,"skill_environment",skill=s)
        print(env)
        assert env.get("runtime")=="windows" and env.get("eda")
        result = action(client,"skill_run",skill=s,run=dict(script="scripts/build.js",args=ARGS,
                        inputs=[dict(name="device.json",text=json.dumps(DESIGN))]))
        print(result["runtime"],result["exit_code"],result["stdout"][:280],result["stderr"][:320])
        assert result["runtime"]=="native" and result["exit_code"]==0 and "Plan: cf-plan" in result["stdout"]
        return
    a,=[a for a in action(client,"list") if a["name"]=="Codex" and a["endpoint"].endswith(":19094")]
    caps=action(client,"capabilities",agent={"id":a["id"]})
    settings=dict(mode="independent",model=caps["preferred"],effort="low",preset="low")
    before=action(client,"skill_runs",skill=s)
    task = ("Use the bound easyeda-eprj3 skill. Read its SKILL.md. Actually run the bundled scripts/build.js "
            "in its skill directory with the arguments "+json.dumps(ARGS)+
            ". Create inputs/device.json containing EXACTLY this JSON, a minimal one-symbol smoke test, "
            "keep pins empty and wires empty: "+json.dumps(DESIGN)+
            ". Do not change a project or run other EDA operations. Do not guess. Return the actual plan line or the error.")
    if mode=="agent":
        task+=" First run lceda-pro doctor and report connected and versionMatch. Then perform the plan above. Use the task's configured local Windows execution mode."
    answer=run_node(client,a["id"],s["id"],mode,task,model,settings)
    after=action(client,"skill_runs",skill=s)
    assert "Plan: cf-plan" in answer, "Plan not returned"
    if mode=="agent":
        assert [x["id"] for x in before]==[x["id"] for x in after], "Unexpected Studio script call"
    else:
        assert after[0]["id"] not in [x["id"] for x in before] and after[0]["runtime"]=="native" and after[0]["exit_code"]==0
    print(mode,"OK")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("space")
    p.add_argument("project")
    p.add_argument("mode",choices=["list","scripts","llm","agent"])
    p.add_argument("--model",default="100002")
    args=p.parse_args()
    smoke(Studio(args.space,args.project),args.mode,args.model)
