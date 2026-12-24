"""Portable authorization checks, plus native interpreter tests on Windows."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
import zipfile

import native_policy as policy
import windows_runtime as runtime

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import codex_skills


def fixture(script="scripts/test.py", code="print(123)", args=None):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as f:
        f.writestr("pkg/SKILL.md", "---\nname: orig\n---\nOriginal")
        f.writestr("pkg/docs/reference.md", "reference")
        f.writestr("pkg/" + script, code)
    raw = data.getvalue()
    request = dict(user="11", space="22", root="pkg/", name="My Skill", description="doc", body="Edited",
                   native=True, archive=base64.b64encode(raw).decode(), script=script, args=args or [])
    return request, {hashlib.sha256(raw).hexdigest(): {"scripts":[script], "eda": True}}


class PolicyTests(unittest.TestCase):
    def test_identity_and_version(self):
        req, rules = fixture()
        policy.check_scope(req, "11", "22")
        for user, space in [("11", "23"), ("12", "22"), ("", "")]:
            with self.assertRaises(ValueError):
                policy.check_scope(req, user, space)
        policy.validate_entry(req, rules)
        for override in ({"archive":base64.b64encode(b"tampered").decode()}, {"root":""},
                         {"script":"docs/reference.md"}, {"script":"powershell"}, {"args":["--gen=a.js"]},
                         {"args":["--cli","foo"]}, {"args":["../outside"]}, {"args":["C:/temp/x"]}):
            with self.assertRaises(ValueError):
                policy.validate_entry({**req,**override}, rules)

    def test_cli_transport_and_verdict(self):
        fmt = ["format", "validate", "--file", "inputs/pcb.epcb2"]
        self.assertFalse(runtime.cli_error(fmt, b'{"ok":true,"value":{"ok":true}}'))
        self.assertTrue(runtime.cli_error(fmt, b'{"ok":true,"value":{"ok":false}}'))
        self.assertTrue(runtime.cli_error(fmt, b'{"ok":true}'))
        self.assertTrue(runtime.cli_error(fmt, b'{"ok":false}'))
        self.assertTrue(runtime.cli_error(fmt, b'not JSON'))
        self.assertTrue(runtime.cli_error(["doctor"], b'{"ok":true,"value":{"connected":false}}'))
        self.assertFalse(runtime.cli_error(["doctor"], b'{"ok":true,"value":{"connected":true,"versionMatch":true}}'))
        self.assertFalse(runtime.cli_error(["--help"], b'help'))

    def test_cli(self):
        req, rules = fixture()
        req["script"] = policy.CLI_NAME
        for args in (["doctor"], ["doc","api","--search","search"], ["format","validate","--file","inputs/a.txt"]):
            policy.validate_entry({**req,"args":args}, rules)
        for args in (["invoke","--code","arbitrary"], ["--help","&"], ["format","validate","--file","inputs/../foo"]):
            with self.assertRaises(ValueError):
                policy.validate_entry({**req,"args":args},rules)
        for name in ("..", "c:/win", "d/../file", "x:file", "x\\file", "/dir", "NUL.txt", "aux", "y. "):
            with self.assertRaises(ValueError):
                policy.portable(name)

    def test_local_job_ticket_and_materialization(self):
        req, rules = fixture()
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            dest = directory / "workspace"
            (directory / ".codex-jobs").mkdir()
            ticket = "b" * 32
            msg = {"metadata": {codex_skills.URI: {"ticket":ticket}}, "extensions":[codex_skills.URI]}
            policy_path = directory / "policy.json"
            policy_path.write_text(json.dumps(rules))
            (directory / ".desktop.json").write_text(json.dumps(dict(user="11",space="22")))
            path = directory / ".codex-jobs" / (ticket + ".json")
            path.write_text(json.dumps(dict(user="11",space="22",skills=[req])))
            job = codex_skills.consume(msg, directory)
            with self.assertRaises(ValueError):
                codex_skills.consume(msg, directory)
            native, _ = codex_skills.materialize(job,dest,directory,policy_path)
            self.assertTrue(native)
            working = dest / "skills" / "my-skill"
            self.assertIn("Edited", (working / "SKILL.md").read_text())
            self.assertTrue((working / "scripts/test.py").is_file())
            self.assertTrue((working / "inputs").is_dir())
            self.assertTrue((working / "outputs").is_dir())
            self.assertIn("skills/my-skill", (dest / ".agents/skills/my-skill/SKILL.md").read_text())
            with self.assertRaises(ValueError):
                codex_skills.materialize({**job,"space":"33"},directory/"other",directory,policy_path)
            selected = {}
            codex_skills.materialize(job, directory / "no-scripts", directory, policy_path, selected,
                                     include_scripts=False)
            self.assertIn("my-skill", selected)
            self.assertFalse(any((directory / "no-scripts").rglob("test.py")))
            self.assertTrue((directory / "no-scripts/.agents/skills/my-skill/docs/reference.md").exists())
            req["native"] = False
            policy.stage_skill(req, directory / "readonly", {})
            self.assertFalse((directory/"readonly/scripts/test.py").exists())
            self.assertTrue((directory/"readonly/docs/reference.md").exists())


@unittest.skipUnless(os.name=="nt","Windows required")
class InterpreterTests(unittest.TestCase):
    node = Path(shutil.which("node") or "node")

    def test_python(self):
        req, rules = fixture(code="""
import os, sys
from pathlib import Path
assert "CHIPFLOW_TEST_SECRET" not in os.environ
assert sys.argv[1:] == ["literal & | ;"]
assert Path("inputs/a.txt").read_text()=="123"
Path("outputs/out.txt").write_text(input())
print("Windows",sys.platform)
""",args=["literal & | ;"])
        req.update(stdin="Text",inputs=[dict(name="a.txt",data="MTIz")])
        os.environ["CHIPFLOW_TEST_SECRET"]="hidden"
        try:
            result=runtime.run(req,self.node,None,rules)
        finally:
            del os.environ["CHIPFLOW_TEST_SECRET"]
        self.assertEqual(result["exit_code"],0,result)
        self.assertIn("win32",result["stdout"])
        self.assertEqual(base64.b64decode(result["files"][0]["data"]),b"Text")

    def test_javascript_and_inputs(self):
        req,rules=fixture("scripts/test.js","console.log(process.platform); process.exit(7)")
        result=runtime.run(req,self.node,None,rules)
        self.assertEqual(result["exit_code"],7)
        self.assertIn("win32",result["stdout"])
        self.assertEqual(result["files"],[])
        for path in ("../outside","nul.txt","x:ads","x\\file","a/../../b"):
            with self.assertRaises(ValueError):
                runtime.run({**req,"inputs":[dict(name=path,data="")]},self.node,None,rules)


if __name__ == "__main__":
    unittest.main()
