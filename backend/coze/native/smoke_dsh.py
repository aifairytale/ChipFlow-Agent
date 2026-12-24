"""Exercise the installed Windows CLI through A2A with a synthetic Messages stream.

Run under WSL with the local DSH service started. No supplier key or model traffic.
"""
import concurrent.futures
import http.server
import json
from pathlib import Path
import secrets
import socketserver
import subprocess
import threading
import time
import urllib.error
import urllib.request

import codex_a2a as a2a
import codex_skills
from dsh_profiles import PROFILES, EFFORTS, TOOLS, permissions

ROOT = Path("/opt/ai-local/coze-studio-0.5.1/chipflow")
FOLDER = ROOT / "agents/.dsh-jobs"
LOCAL = json.loads((ROOT / "agents/.dsh-local.json").read_text())
TOKEN = (ROOT / "dsh.token").read_text().strip()


installed = Path(__file__).resolve().parents[3] / ".runtime/dsh.json"
windows_root = json.loads(installed.read_text(encoding="utf-8-sig"))["root"]
jobs = Path(subprocess.check_output(["wslpath", "-a", windows_root.replace("\\", "/")],
                                    text=True).strip()) / "jobs"


def verify_cleaned(task_id):
    assert jobs.is_dir()
    for _ in range(60):
        if not any(jobs.glob(task_id[:8] + "-*")):
            return
        time.sleep(0.1)
    raise AssertionError("DSH task directory left behind after completion or cancellation")


def call(path, data=None, token=TOKEN):
    req = urllib.request.Request(LOCAL["origin"] + path, headers={
        "Authorization": "Bearer " + token, "A2A-Version": "1.0", "Content-Type": "application/a2a+json"},
        data=json.dumps(data).encode() if data is not None else None)
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=12) as r:
        return json.load(r)


class FakeMessages(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        assert self.headers["X-Api-Key"] == self.server.ticket
        assert self.path == "/v1/messages"
        assert body["model"] == "deepseek-v4-flash"
        self.server.calls.append(body)
        events = [
            dict(type="message_start", message=dict(id="msg_test", role="assistant", type="message",
                 content=[], model=body["model"], usage=dict(input_tokens=60, output_tokens=0))),
            dict(type="content_block_start", index=0, content_block=dict(type="text", text="")),
            dict(type="content_block_delta", index=0, delta=dict(type="text_delta", text=self.server.reply)),
            dict(type="content_block_stop", index=0),
            dict(type="message_delta", delta=dict(stop_reason="end_turn", stop_sequence=None), usage=dict(output_tokens=8)),
            dict(type="message_stop"),
        ]
        raw = "".join("event: " + e["type"] + "\ndata: " + json.dumps(e) + "\n\n" for e in events).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def run(name, cancel=False, *, effort=None, custom=None, allow_web=False):
    use_default = effort is None and name == "coze-mini"
    effort = "low" if use_default else effort or EFFORTS[list(PROFILES).index(name)]
    if name == "coze-custom" and custom is None:
        custom = dict(sandbox="workspace-write", approval="ask")
    allowed = permissions(name, custom)
    system = "系统角色-" + secrets.token_hex(6)
    user = "用户任务-" + secrets.token_hex(6)
    settings = dict(profile=name, effort=effort, systemPrompt=system, allowWeb=allow_web)
    if use_default:
        del settings["effort"]
    if custom is not None:
        settings["permissions"] = custom
    ticket = secrets.token_hex(16)
    text = "OK-" + secrets.token_hex(4)
    job = FOLDER / (ticket + ".json")
    address = FOLDER / (ticket + ".sock")
    FOLDER.mkdir(mode=0o700,exist_ok=True)
    data = {"user": LOCAL["user"], "space": LOCAL["space"], "model": "deepseek-v4-flash", "skills":[]}
    job.write_text(json.dumps(data))
    msg = {"message": dict(role="ROLE_USER", messageId=secrets.token_hex(16), parts=[{"text":user}],
            metadata={a2a.EXTENSION:settings,codex_skills.URI:{"ticket":ticket}},
            extensions=[a2a.EXTENSION,codex_skills.URI])}
    try:
        with socketserver.UnixStreamServer(str(address), FakeMessages) as srv:
            srv.reply, srv.calls, srv.ticket = text, [], ticket
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                task = call("/message:send", msg)["task"]
                url = "/tasks/" + task["id"]
                # A cold Windows CLI can spend more than a minute loading modules
                # while WSL is also starting. Use the same budget as the bridge.
                deadline = time.monotonic() + 600
                while time.monotonic() < deadline:
                    task = call(url)
                    status = task["status"]["state"]
                    if status == "TASK_STATE_WORKING" and cancel:
                        assert any(jobs.glob(task["id"][:8] + "-*"))
                        time.sleep(.6)
                        assert call(url + ":cancel", {})["status"]["state"] == "TASK_STATE_CANCELED"
                        verify_cleaned(task["id"])
                        print("Cancellation and cleanup verified", flush=True)
                        return
                    if status not in {"TASK_STATE_SUBMITTED","TASK_STATE_WORKING"}:
                        break
                    time.sleep(.5)
                else:
                    call(url + ":cancel", {})
                    verify_cleaned(task["id"])
                    raise TimeoutError(f"{name} did not complete within the DSH runtime limit")
                print(name,status,"model requests",len(srv.calls),flush=True)
                assert status=="TASK_STATE_COMPLETED" and task["artifacts"][0]["parts"][0]["text"]==text
                verify_cleaned(task["id"])
                assert len(srv.calls)==1
                req=srv.calls[0]
                instructions = json.dumps(req.get("system"), ensure_ascii=False)
                messages = json.dumps(req["messages"], ensure_ascii=False)
                assert system in instructions and system not in messages
                assert user in messages and user not in instructions
                # Check the effective DSH runtime context, not only our own option parser.
                context = instructions + messages
                assert f"Current DSH file policy: {allowed.sandbox}." in context
                assert allowed.approval == "never"
                assert "Approval prompts are disabled in this session" in context
                enabled = effort != "off"
                assert req["thinking"]["type"] == ("enabled" if enabled else "disabled")
                assert req.get("output_config", {}).get("effort") == (effort if enabled else None)
                tools = {item["name"] for item in req.get("tools", [])}
                print(name, effort, allowed.sandbox, allowed.approval, "tools", sorted(tools), flush=True)
                assert ("pwsh" in tools) == allowed.terminal and "bash" not in tools
                expected = allowed.names | ({"web_fetch", "web_search"} if allow_web and not allowed.blocked else set())
                assert tools == expected, (tools - expected, expected - tools)
                # A writable sandbox alone must never provide the desktop adapter.
                assert not any(t.endswith("__run_eda") for t in tools)
                assert ticket not in json.dumps(req)
                try:
                    call("/message:send",msg)
                    raise AssertionError("replayed ticket accepted")
                except urllib.error.HTTPError as e:
                    assert e.code == 400
            finally:
                srv.shutdown()
    finally:
        address.unlink(missing_ok=True)
        job.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        call("/.well-known/agent-card.json",token="bad")
        raise AssertionError("invalid token accepted")
    except urllib.error.HTTPError as err:
        assert err.code==401
    card=call("/.well-known/agent-card.json")
    assert [i["id"] for i in card["capabilities"]["extensions"][0]["params"]["profiles"]]==list(PROFILES)
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        list(pool.map(run,PROFILES))
    run("coze-custom", effort="off", custom=dict(sandbox="read-only", approval="never"), allow_web=True)
    run("coze-custom", effort="low", custom=dict(write=True, terminal=False, eda=False))
    # Older nodes can still send "ask". Their effective policy must be automatic.
    for sandbox, approval in (("read-only", "ask"), ("workspace-write", "never"),
                              ("danger-full-access", "never"), ("danger-full-access", "ask")):
        run("coze-custom", effort="low", custom=dict(sandbox=sandbox, approval=approval))
    run("coze-custom", effort="low", allow_web=True, custom=dict(
        sandbox="danger-full-access", approval="never", allow=sorted(TOOLS), disableTools=True))
    run("coze-custom", effort="low", custom=dict(sandbox="read-only", allow=["read", "grep", "pwsh"]))
    run("coze-custom", effort="low", custom=dict(sandbox="workspace-write", allow=sorted(TOOLS),
        additionalWritableRoots=[windows_root + "\\outputs"], enableRunInBackground=True, promoteOnTimeout=True,
        maxActiveSubagents=3, maxDepth=2, maxConcurrentJobsPerOwner=2))
    run("coze-mini", True)
    print("DSH isolated runs OK")
