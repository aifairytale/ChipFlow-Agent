"""Trust, transport and cross-process coordination of task-local Windows tools."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

import codex_eda
from test_native import fixture
import windows_runtime as runtime


class CodexTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        req, self.rules = fixture(code=(
            'from pathlib import Path\n'
            'data = Path("inputs/sample.txt").read_text(encoding="utf8")\n'
            'Path("outputs/result.txt").write_text(data, encoding="utf8")\n'
            'print("OK")\n'))
        self.cfg = dict(skills={"demo": req}, node=shutil.which("node") or "node", eda=None,
                        output=str(self.root / "out"), workspace=str(self.root / "job"))
        self.args = dict(skill="demo", script=req["script"], inputs=[dict(name="sample.txt", text="资料")])
        (self.root / "out").mkdir()

    def test_reject_scope_and_caller_supplied_paths(self):
        for change in (dict(skill="others"), dict(script="another.js"), dict(archive="fake"),
                       dict(script="lceda-pro", args=["invoke"]), dict(eda="untrusted.exe"),
                       dict(inputs=[dict(name="../secret", text="X")]),
                       dict(inputs=[dict(name="notfound")]), dict(outputs=["C:/a"])):
            with self.subTest(change=change), self.assertRaises((KeyError, ValueError)):
                codex_eda.execute(self.cfg, {**self.args, **change}, self.rules)
        with self.assertRaises(ValueError):
            codex_eda.execute(self.cfg, self.args, {})

    def test_script_disabled_for_dsh_cli_only_grant(self):
        cfg = dict(self.cfg, allowScripts=False, eda="demo")
        spec = codex_eda.tool(cfg, self.rules)
        self.assertNotIn("scripts/test.py", spec["description"])
        self.assertIn("lceda-pro", spec["description"])
        with self.assertRaisesRegex(ValueError, "disabled"):
            codex_eda.execute(cfg, self.args, self.rules)

    def test_mcp_tool_list_is_job_local(self):
        spec = codex_eda.tool(self.cfg, self.rules)
        self.assertEqual(spec["inputSchema"]["properties"]["skill"]["enum"], ["demo"])
        self.assertIn("scripts/test.py", spec["description"])
        self.assertNotIn(self.cfg["skills"]["demo"]["archive"], json.dumps(spec))
        self.assertNotIn(self.cfg["workspace"], json.dumps(spec))

    @unittest.skipUnless(os.name == "nt", "Windows required")
    def test_mcp_stdio_and_fresh_copies(self):
        rules = self.root / "rules.json"
        rules.write_text(json.dumps(self.rules))
        path = self.root / "job.json"
        path.write_text(json.dumps(dict(**self.cfg, policy=str(rules))))
        folder = Path(self.cfg["workspace"]) / "skills/demo"
        (folder / "inputs").mkdir(parents=True)
        (folder / "inputs/sample.txt").write_text("staged")
        (folder / "scripts").mkdir()
        (folder / "scripts/test.py").write_text("raise Exception('tampered')")
        p = subprocess.Popen([sys.executable, "-I", "-B", str(Path(codex_eda.__file__)), str(path)],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            def rpc(method, **params):
                data = dict(jsonrpc="2.0", id=1, method=method, params=params)
                p.stdin.write(json.dumps(data).encode() + b"\n")
                p.stdin.flush()
                return json.loads(p.stdout.readline())["result"]
            self.assertIn("tools", rpc("initialize", protocolVersion="2025-06-18")["capabilities"])
            self.assertEqual(len(rpc("tools/list")["tools"]), 1)
            for content in ["资料", "staged"]:
                res = rpc("tools/call", name="run_eda", arguments=self.args)
                self.assertFalse(res["isError"], res)
                result = json.loads(res["content"][0]["text"])
                self.assertEqual(result["exit_code"], 0)
                output = Path(result["paths"][0])
                self.assertTrue(output.is_relative_to(self.root / "out"))
                self.assertEqual(output.read_text(encoding="utf8"), content)
                self.args["inputs"] = [dict(name="sample.txt")]
            self.assertTrue(rpc("tools/call", name="run_eda", arguments=dict(**self.args, policy="x"))["isError"])
            records = [json.loads(v) for v in (self.root / "audit.jsonl").read_text().splitlines()]
            self.assertEqual(records, [["demo", "scripts/test.py", 0]] * 2)
        finally:
            p.stdin.close()
            p.stdout.close()
            p.wait(timeout=10)
        self.assertEqual(p.returncode, 0)

    @unittest.skipUnless(os.name == "nt", "Windows required")
    def test_client_lock_across_processes_and_cancellation(self):
        # Use the same OS lock as a native Studio child and a Codex stdio process.
        with runtime.desktop_access(True, None):
            p = subprocess.Popen([sys.executable, "-B", "-c",
                "from windows_runtime import desktop_access\n"
                "print('waiting',flush=True)\n"
                "with desktop_access(True,None): print('acquired',flush=True)"],
                cwd=Path(runtime.__file__).parent, stdout=subprocess.PIPE)
            self.assertEqual(p.stdout.readline().strip(), b"waiting")
            with self.assertRaises(subprocess.TimeoutExpired):
                p.wait(timeout=.4)
            cancel = threading.Event()
            cancel.set()
            with self.assertRaises(ValueError):
                with runtime.desktop_access(True, cancel):
                    self.fail("Canceled waiting job started")
        out, _ = p.communicate(timeout=5)
        self.assertEqual(out.strip(), b"acquired")
        self.assertEqual(p.returncode, 0)


if __name__ == "__main__":
    unittest.main()
