"""Offline unit tests. Set CHIPFLOW_DOCKER_TEST=1 to also exercise the actual isolation boundary."""
import base64
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import runner
import worker


def package(*files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files:
            z.writestr(name, data)
    return base64.b64encode(buf.getvalue()).decode()


def basic(script="print('ok')"):
    return dict(archive=package(("SKILL.md", "Example"), ("scripts/test.py", script)),
                root="", script="scripts/test.py", args=[])


class DispatcherTests(unittest.TestCase):
    def test_eda_requires_owner_and_fixed_operations(self):
        for packet in [{"user": "other", "operation": "eda_status"},
                       {"user": "42", "operation": "other"},
                       {"user": "42", "operation": "eda_docs", "body": {"scope": "api", "keyword": "-x"}},
                       {"user": "42", "operation": "eda_validate", "body": {"source": ""}}]:
            with self.assertRaises(ValueError):
                worker.eda(packet, "lceda-pro.exe", None, "42")

    def test_cli_validation_uses_inner_verdict(self):
        for outer, inner in [(True, False), (False, True), (True, True)]:
            reply = json.dumps(dict(ok=outer, value=dict(ok=inner)))
            with tempfile.TemporaryDirectory() as temp, patch.object(
                    worker, "cli_run", return_value=reply) as cli, patch.object(
                    worker.subprocess, "check_output", return_value="file.txt"):
                result = worker.eda({"operation": "eda_validate", "user": "42", "body": {"source": "sample"}},
                                    "lceda-pro.exe", temp, "42")
                self.assertIs(result["ok"], outer and inner)
                self.assertEqual(list(Path(temp).iterdir()), [])
                cli.assert_called_once_with("lceda-pro.exe", "format", "validate", "--file", "file.txt",
                                            "--max-problems", "10")

    def test_eda_docs_filter(self):
        with patch.object(worker, "cli_run", return_value='{"ok":true,"value":{"total":1,"matches":["m"]}}') as cli:
            result = worker.eda({"operation": "eda_docs", "user": "42", "body":
                                 {"scope": "api", "keyword": "createBoard"}}, "app", None, "42")
            self.assertEqual(json.loads(result["result"]), ["m"])
            cli.assert_called_once_with("app", "doc", "api", "--search", "createBoard")


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        scoped = patch.object(runner, "ROOT", Path(temp.name) / "skill")
        scoped.start()
        self.addCleanup(scoped.stop)

    def test_rehydrate(self):
        req = basic()
        req["inputs"] = [{"name": "work", "data": package(("demo/pcb/sheet.txt", "test")), "unpack": True}]
        runner.unpack(req)
        self.assertEqual(Path("inputs/work/demo/pcb/sheet.txt").read_text(), "test")

    def test_unsafe_rehydration(self):
        for bad in ("../../outside", "../tool.py", "x/./y", "a\\b", "a:b", "/root", "s\nn"):
            with self.assertRaises(ValueError, msg=bad):
                runner.extract(base64.b64decode(package((bad, "x"))), folder="inputs/work/")
        with self.assertRaises(ValueError):
            runner.extract(base64.b64decode(package(("big", "1234567"))), budget=6)

    def test_links(self):
        entry = zipfile.ZipInfo("link")
        entry.external_attr = (0o120777 << 16)
        with self.assertRaises(ValueError):
            runner.extract(base64.b64decode(package((entry, "target"))))

    def test_does_not_execute_import(self):
        req = basic("open('do-not-create', 'w').close()")
        runner.unpack(req)
        self.assertFalse(Path("do-not-create").exists())
        with self.assertRaises(ValueError):
            runner.relative_script("SKILL.md")


@unittest.skipUnless(os.getenv("CHIPFLOW_DOCKER_TEST") == "1", "requires the skills image and Docker")
class IsolationTests(unittest.TestCase):
    def run_packet(self, req):
        return worker.sandbox(json.dumps(req).encode())

    def test_python_files_reuse(self):
        req = basic("""import os, sys, socket, pathlib
assert os.getuid() == 65534
assert {n for i,n in socket.if_nameindex()} == {'lo'}
assert not pathlib.Path('/var/run/docker.sock').exists()
assert not pathlib.Path('/opt/chipflow-agents').exists()
assert not pathlib.Path('/mnt/c').exists()
assert 'CHIPFLOW_AGENT_KEY_FILE' not in os.environ
assert os.statvfs('/').f_flag & os.ST_RDONLY
assert sys.argv[1:] == ['one item', '--x']
p = pathlib.Path('outputs/demo')
p.mkdir()
p.joinpath('text').write_text(pathlib.Path('inputs/data').read_text()+input())
print('isolated')
""")
        req.update(args=["one item", "--x"], stdin="你好", inputs=[dict(name="data", data="QUJD")])
        result = self.run_packet(req)
        self.assertEqual(result.get("exit_code"), 0, result)
        self.assertEqual(result["stdout"].strip(), "isolated")
        reuse = basic("print(open('inputs/work/demo/text').read())")
        reuse["inputs"] = [dict(name="work", unpack=True, data=result["files"][0]["data"])]
        result = self.run_packet(reuse)
        self.assertEqual(result["stdout"].strip(), "ABC你好")

    def test_argv_and_nonzero(self):
        req = dict(script="a.js", archive=package(("a.js", "console.log(process.argv[2]);process.exit(9)")),
                   args=["x | & y"])
        result = self.run_packet(req)
        self.assertEqual(result.get("exit_code"), 9, result)
        self.assertEqual(result["stdout"].strip(), "x | & y")
        self.assertEqual(result["files"], [])

    def test_builtin_environment_probe(self):
        probe = (Path(__file__).resolve().parent / "probe_environment.py").read_text()
        result = self.run_packet(basic(probe))
        self.assertEqual(result["exit_code"], 0, result)
        info = json.loads(result["stdout"])
        self.assertTrue(info["non_root"] and info["read_only"] and info["loopback_only"])
        self.assertIn("ws", info["npm"])
        self.assertIn("ajv", info["npm"])
        self.assertTrue(info["node"].startswith("v22."))
        self.assertTrue(info["python"].startswith("3.12."))

    def test_limits_and_symlinks(self):
        req = basic("import os; os.symlink('/etc/hosts','outputs/link')")
        result = self.run_packet(req)
        self.assertIn("links", result.get("error", "").lower(), result)
        req = basic("print('z'*40000)")
        self.assertIn("truncated", self.run_packet(req)["stdout"])

    def test_timeout(self):
        req = basic("import time; time.sleep(35)")
        self.assertEqual(self.run_packet(req)["exit_code"], 124)


if __name__ == "__main__":
    unittest.main()
