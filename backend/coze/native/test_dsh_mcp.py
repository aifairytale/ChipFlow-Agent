"""Exercise real task permissions with the Studio DSH CLI and a local fake model."""
import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch


def mcp_fixture(audit):
    for line in sys.stdin:
        req = json.loads(line)
        if "id" not in req:
            continue
        method = req["method"]
        if method == "initialize":
            result = dict(protocolVersion=req["params"]["protocolVersion"], capabilities={"tools": {}},
                          serverInfo=dict(name="demo", version="1"))
        elif method == "tools/list":
            result = dict(tools=[dict(name=name, description=name, inputSchema=dict(type="object", properties={}))
                                 for name in ("lookup", "edit")])
        elif method == "tools/call":
            with open(audit, "a", encoding="utf-8") as log:
                log.write(req["params"]["name"] + "\n")
            result = dict(content=[dict(type="text", text="LOCAL_MCP_RESULT")])
        else:
            result = {}
        print(json.dumps(dict(id=req["id"], jsonrpc="2.0", result=result)), flush=True)


class Messages(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if self.path != "/v1/messages":
            self.server.unexpected.append(self.path)
            return self.send_error(404)
        turn = len(self.server.requests)
        self.server.requests.append(body)
        events = [
            dict(type="message_start", message=dict(id=f"msg_{turn}", role="assistant", type="message",
                 content=[], model=body["model"], usage=dict(input_tokens=40, output_tokens=0)))]
        if turn < len(self.server.plan):
            name, arguments = self.server.plan[turn]
            block = dict(type="tool_use", name=name, id=f"call_{turn}", input={})
            delta = dict(type="input_json_delta", partial_json=json.dumps(arguments))
        else:
            block = dict(type="text", text="")
            delta = dict(type="text_delta", text="DONE")
        events.extend([
            dict(type="content_block_start", index=0, content_block=block),
            dict(type="content_block_delta", index=0, delta=delta),
            dict(type="content_block_stop", index=0),
            dict(type="message_delta", delta=dict(stop_reason="tool_use" if block["type"] == "tool_use" else "end_turn",
                                                 stop_sequence=None), usage=dict(output_tokens=8)),
            dict(type="message_stop")])
        raw = "".join("event: " + e["type"] + "\ndata: " + json.dumps(e) + "\n\n" for e in events).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


@unittest.skipUnless(os.name == "nt" and os.environ.get("CHIPFLOW_DSH_TEST") == "1", "needs Studio DSH")
class MCP(unittest.TestCase):
    def test_only_selected_tool_can_execute(self):
        self.run_job("mcp")

    def test_automatic_policy_does_not_grant_escalation(self):
        self.run_job("escalation")

    def test_only_granted_extra_directory_is_writable(self):
        self.run_job("roots")

    def run_job(self, case):
        from dsh_access import RUNTIME
        from dsh_profiles import create_profile, permissions
        from dsh_windows import execution_flags
        from install_dsh import cli, windows_env
        root = Path(json.loads((RUNTIME / "dsh.json").read_text(encoding="utf-8-sig"))["root"])
        with tempfile.TemporaryDirectory(dir=root / "jobs") as tmp, http.server.ThreadingHTTPServer(
                ("127.0.0.1", 0), Messages) as server:
            server.requests, server.unexpected = [], []
            output = Path(tmp) / "output"
            if case == "escalation":
                opts = dict(sandbox="read-only", allow=["pwsh"], approval="ask")
                server.plan = [("pwsh", dict(command="Write-Output 'TEST_MARKER'", description="Sandbox test",
                                             sandbox_permissions="workspace-write", justification="Test escalation"))]
            elif case == "roots":
                extra = Path(tmp) / "目录 with spaces"
                other = Path(tmp) / "unselected"
                for folder in [extra, other, output]:
                    folder.mkdir()
                opts = dict(sandbox="workspace-write", allow=["write"], additionalWritableRoots=[str(extra)])
                server.plan = [("write", dict(file_path=str(folder / "marker.txt"), content="OK"))
                               for folder in [other, extra, output]]
            else:
                opts = dict(sandbox="read-only", allow=[], mcp={"demo": ["lookup"]})
                server.plan = [("mcp__demo__edit", {}), ("mcp__demo__lookup", {})]
            threading.Thread(target=server.serve_forever, daemon=True).start()
            home, workspace, audit = Path(tmp) / "home", Path(tmp) / "work", Path(tmp) / "audit"
            workspace.mkdir()
            env = windows_env(root, home)
            env.update(DEEPSEEK_API_KEY="local-test", DEEPSEEK_BASE_URL="http://127.0.0.1:" + str(server.server_port))
            servers = {"demo": dict(transport="stdio", command=sys.executable, tools=["lookup", "edit"],
                                    args=["-I", "-B", str(Path(__file__).resolve()), "serve", str(audit)])}
            policy = permissions("coze-custom", opts, servers=servers)
            flags = execution_flags("coze-custom", policy, output)
            with patch("dsh_profiles.project_servers", return_value=servers):
                create_profile(home, "coze-custom", "deepseek-v4-flash", effort="off", custom=opts)
            try:
                result = subprocess.run([*cli(root), *flags, "-"], env=env, cwd=workspace,
                                        input=b"Check tool permissions.", timeout=70, capture_output=True,
                                        creationflags=subprocess.CREATE_NO_WINDOW)
            finally:
                server.shutdown()
            self.assertEqual(result.returncode, 0, result.stderr[-600:])
            self.assertEqual(server.unexpected, [])
            if case == "roots":
                self.assertEqual(len(server.requests), 4)
                self.assertFalse((other / "marker.txt").exists())
                for folder in [extra, output]:
                    self.assertEqual((folder / "marker.txt").read_text().strip(), "OK")
                return
            if case == "escalation":
                self.assertEqual(len(server.requests), 2)
                # Check the tool result only. Its original command contains the marker.
                reply = server.requests[-1]["messages"][-1]["content"]
                self.assertEqual(reply[0]["type"], "tool_result")
                self.assertNotIn("TEST_MARKER", json.dumps(reply))
                return
            self.assertEqual(len(server.requests), 3)
            for req in server.requests:
                self.assertEqual([t["name"] for t in req.get("tools", [])], ["mcp__demo__lookup"])
            self.assertEqual(audit.read_text().splitlines(), ["lookup"])
            self.assertIn("LOCAL_MCP_RESULT", json.dumps(server.requests[-1]["messages"]))


if __name__ == "__main__":
    if sys.argv[1:2] == ["serve"]:
        mcp_fixture(sys.argv[2])
    else:
        unittest.main()
