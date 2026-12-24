"""All management operations and all writes use doubles. Never touches an EDA client."""
import base64
import hashlib
import io
import os
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import zipfile

from cli_contract import DETECTOR, DETECTOR_SHA256, TOOLS, schema, usage
from cli_jobs import CLIJobs, access
from cli_validation import built_in, fingerprint, needs_approval, scope, validate
import cli_windows as host

BASE = {"user": "10", "space": "20", "task": "30"}
REF = "cf_" + "a" * 32 + "_" + "b" * 32 + "_0"
READ = "return await eda.dmt_Pcb.getAllPcbsInfo();"
REV = "d" * 64


def packet(op, **body):
    return dict(BASE, operation="cli_" + op, body=body)


def attach(p, name="batch.js", data=READ.encode()):
    return dict(p, artifact={"data": base64.b64encode(data).decode(), "name": name,
                             "sha256": hashlib.sha256(data).hexdigest()})


def zipped(*names):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        for name in names:
            z.writestr(name, b"test fixture")
    return data.getvalue()


class Contract(unittest.TestCase):
    def test_all_layers_and_cases(self):
        root = Path(__file__).resolve().parent.parent
        self.assertEqual(len(TOOLS), 18)
        self.assertEqual([t["id"] for t in TOOLS.values()], list(range(9860004, 9860022)))
        self.assertEqual(hashlib.sha256(DETECTOR.read_bytes().replace(b"\r\n", b"\n")).hexdigest(), DETECTOR_SHA256)
        model = json.loads((root / "eda_manifest.json").read_text("utf8"))
        api = (root / "eda_api.yaml").read_text("utf8")
        meta = (root / "eda_meta.yaml").read_text("utf8")
        self.assertEqual(api.count("operationId:"), 21)
        self.assertEqual(meta.count("tool_id:"), 21)
        self.assertIn("name_for_model: chipflow_eda", meta)
        for old in ("eda_status", "eda_docs", "eda_validate"):
            self.assertIn("operationId: " + old, api)
        cases = json.loads((root / "cli_cases.json").read_text("utf8"))
        for row in model:
            name = row["name"]
            self.assertEqual(row["schema"], schema(TOOLS[name]))
            self.assertTrue(row["description"].startswith(usage(TOOLS[name])))
            self.assertIn("operationId: " + name, api)
            self.assertIn(f'tool_id: {row["id"]},', meta)
            self.assertEqual(sum(c[0] == name for c in cases), 3)
        for op, prompt, args in cases:
            self.assertNotIn("cli_", prompt)
            p = dict(BASE, operation=op, body={k: REF if v in ("{sheet}", "{script}", "{project}") else v
                                             for k, v in args.items()})
            if "path" in args:
                p = attach(p, "demo.zip", zipped("board/project.eprj3"))
            if "file" in args:
                p = attach(p, "sheet.esch2")
            if "code_file" in args:
                p = attach(p)
            validate(p)

    def test_bad_args(self):
        for q in [
            packet("detect", timeout=0), packet("detect", timeout=301), packet("detect", doctor="true"),
            packet("search", query="--owner"), packet("help", command="--mcp"), packet("help", command="; ls"),
            packet("doc_api", method_name="add"), packet("doc_format", class_name="A", search="test"),
            packet("mode_switch", target="online"), packet("session_close", session="S1", destroy=1),
            packet("open", path=r"C:\user\personal.eprj3"), packet("open", path="../board.zip"),
            packet("format_validate", file="/tmp/unknown"), attach(packet("format_validate", file=REF, max_problems=True)),
            packet("invoke", code=READ), packet("invoke", session="S1", code=READ, fn="run"),
            packet("invoke", session="S1", fn=REF), packet("invoke", session="S1", code=READ, args=[]),
            packet("invoke", session="S1", code=READ, timeout=600001), packet("invoke", session="S1", fn="run", timeout=0),
            packet("invoke", session="S1", code="--help"), packet("invoke", session="--help", code=READ),
            packet("invoke", session="S1", code=READ, approved="yes"), packet("export"), packet("run"),
            dict(packet("session_list"), task="x/../../x"), dict(packet("session_list"), task=30),
            attach(packet("invoke", session="S1", code_file=REF), "untrusted.exe"),
            attach(packet("open", path=REF), "x.py")
        ]:
            with self.subTest(op=q["operation"], body=q["body"]), self.assertRaises(ValueError):
                validate(q)
        p = attach(packet("invoke", session="S1", code_file=REF))
        p["artifact"]["data"] = base64.b64encode(b"modified").decode()
        with self.assertRaises(ValueError):
            validate(p)

    def test_exact_authorization(self):
        p = packet("invoke", session="S1", code=READ)
        self.assertTrue(built_in(p))
        self.assertTrue(built_in(attach(packet("invoke", session="S1", code_file=REF))))
        self.assertFalse(needs_approval(packet("open", headless=True)))
        self.assertTrue(needs_approval(packet("open", headless=False)))
        for param in [dict(code=READ + "/* changed */"), dict(ext_uuid="x"), dict(args={"key": 5})]:
            other = dict(p, body={**p["body"], **param})
            self.assertTrue(needs_approval(other))
            self.assertNotEqual(fingerprint(p), fingerprint(other))
        for key in ("user", "space", "task", "revision"):
            self.assertNotEqual(fingerprint(p), fingerprint(dict(p, **{key: "99"})))

    def test_default_function_requires_approval(self):
        implicit = packet("invoke", session="S1")
        explicit = packet("invoke", session="S1", fn="run")
        self.assertEqual(validate(implicit), validate(explicit))
        self.assertEqual(fingerprint(implicit), fingerprint(explicit))
        self.assertTrue(needs_approval(implicit))
        self.assertNotIn("fn", validate(packet("invoke", session="S1", code=READ)))
        self.assertNotIn("fn", validate(attach(packet("invoke", session="S1", code_file=REF))))

    def test_detector_no_binary_and_no_probe(self):
        def respond(_, argv, timeout, text=False):
            self.assertIn("-NoProbe", argv)
            self.assertIn("-TimeoutSec", argv)
            if text:
                self.assertIn("-Text", argv)
                return {"ok": False, "value": "No installation found"}
            return {"ok": False, "selected": None, "doctor": None}
        with patch.object(host, "run", side_effect=respond):
            result = host.detect(Path("pwsh"), dict(no_probe=True, text=True), None)
        self.assertFalse(result["ok"])
        self.assertIsNone(result["value"]["cliCapable"])
        self.assertFalse(result["value"]["configured"])
        self.assertIn("No installation", result["value"]["text"])
        with patch.object(host, "DETECTOR_SHA256", "modified"), self.assertRaises(ValueError):
            host.detect(Path("pwsh"), {}, None)

    def test_redaction_and_verdict(self):
        out = host.limited("cli_format_validate", {"ok": True, "value": {"ok": False, "summary": {"errors": 1},
            "problems": [{"file": r"D:\secret\file.esch2"}]}, "logs": ["internal"]}, {})
        self.assertFalse(out["valid"])
        self.assertNotIn("secret", json.dumps(out))
        self.assertNotIn("logs", out)
        self.assertEqual(host.redact("https://example.invalid/doc"), "https://example.invalid/doc")
        index = host.limited("cli_doc_api", {"ok": True, "value": {"matches": list(range(100))}}, {"search": "Wire"})
        self.assertTrue(index["truncated"])
        self.assertEqual(len(index["value"]["matches"]), 12)
        large = host.limited("cli_doc_format", {"ok": True, "value": {"data": ["A"*25000]}}, {})
        self.assertIn("next", large["value"])
        self.assertLess(len(json.dumps(large)), 6500)

    def test_bare_docs_never_return_full_catalog_or_implementation(self):
        types = [{"name": "T" + str(i), "comment": "private detail"} for i in range(41)]
        for op in ("cli_doc_api", "cli_doc_format", "cli_doc_external"):
            body = {"session": "S1"} if op == "cli_doc_external" else {}
            group = "groups" if body else "types"
            reply = {"ok": True, "value": {group: types, "callConventions": {"internal": True}}}
            answer = host.limited(op, reply, body)
            self.assertTrue(answer["truncated"])
            self.assertEqual(answer["value"]["total"], 41)
            self.assertEqual(answer["value"]["index"], ["T" + str(i) for i in range(12)])
            self.assertIn("class_name", answer["value"]["next"])
            self.assertNotIn("private detail", json.dumps(answer))
            self.assertNotIn("callConventions", json.dumps(answer))
        response = {"ok": False, "error": {"code": "COMMAND_SPACE_NOT_READY"}}
        self.assertEqual(host.limited("cli_doc_external", response, {"session": "S1"}), response)
        self.assertEqual(host.doc_index("cli_doc_external", {"groups": {"demo": ["private"]}})["index"], ["demo"])


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.exe = self.tmp / "lceda-pro.exe"
        self.exe.touch()
        self.argv, self.sessions, self.mode = [], [], "HALF_OFFLINE"
        self.invoke_reply = dict(ok=True, value={"ok": True})
        self.connected = True
        self.selected = {"selectedMatchesConfig": True, "configured": True, "cliCapable": True}
        for name, fn in (("run", self.run_cli), ("detect", lambda *args: {"ok": True, "value": self.selected})):
            mock = patch.object(host, name, side_effect=fn)
            mock.start()
            self.addCleanup(mock.stop)

    def run_cli(self, exe, argv, *args, **opts):
        self.assertEqual(exe, self.exe)
        self.argv.append(argv)
        if argv == ["doctor"]:
            return dict(ok=True, value={"connected": self.connected, "versionMatch": True})
        if argv == ["mode", "query"]:
            return dict(ok=True, value={"mode": self.mode})
        if argv == ["session", "list"]:
            return dict(ok=True, value=list(self.sessions))
        if argv[0] == "open":
            entry = dict(sessionId="S1", origin="cli", renderId="R1",
                         path=argv[argv.index("--path")+1] if "--path" in argv else "")
            self.sessions.append(entry)
            return dict(ok=True, value=entry)
        if argv[0] == "invoke":
            if "--code-file" in argv:
                self.assertTrue(Path(argv[argv.index("--code-file")+1]).is_file())
            return dict(self.invoke_reply)
        if argv[:2] in (["session", "close"], ["session", "abort"]):
            self.sessions = []
        if argv[:2] == ["format", "validate"]:
            self.assertEqual(Path(argv[3]).read_bytes(), b"source")
            return dict(ok=True, value={"ok": False})
        return dict(ok=True, value={})

    def call(self, p):
        return host.Editor(p, self.exe, None, self.tmp).execute()

    def opened(self):
        p = attach(packet("open", path=REF), "Smoke Board.zip", zipped("My design/index.eprj3", "My design/sheet.esch2"))
        reply = self.call(p)
        self.assertEqual(reply["sessionId"], "S1")
        self.assertNotIn("path", reply["value"])
        return Path(self.sessions[0]["path"])


class EditorTests(Fixture):
    def test_archive_guards(self):
        for names in (("../escape",), ("a.js",), ("a.eprj3", "b.eprj3"), ("C:/dir/file",)):
            with self.assertRaises(ValueError):
                self.call(attach(packet("open", path=REF), "a.zip", zipped(*names)))
        self.assertFalse(any(args[0] == "open" for args in self.argv))
        self.selected["selectedMatchesConfig"] = False
        with self.assertRaises(ValueError):
            self.call(packet("open"))

    def test_ownership_and_cleanup(self):
        index = self.opened()
        for key in ("task", "user", "space"):
            self.assertFalse(self.call(dict(packet("session_list"), **{key:"99"}))["value"])
            with self.assertRaises(ValueError):
                self.call(dict(packet("session_close", session="S1"), **{key:"99"}))
        for key, value in [("origin", "user"), ("renderId", "other"), ("path", "other")]:
            row = self.sessions[0]
            saved = row[key]
            row[key] = value
            with self.assertRaises(ValueError):
                self.call(packet("session_close", session="S1"))
            abort = packet("session_abort", session="S1")
            with self.assertRaises(ValueError):
                self.call(dict(abort, approved=fingerprint(abort)))
            self.assertFalse(self.call(packet("finish"))["ok"])
            self.assertTrue(index.exists())
            row[key] = saved
        self.assertTrue(self.call(packet("finish"))["ok"])
        self.assertFalse(index.exists())
        self.assertEqual(self.argv[-1], ["session","close","--session","S1","--destroy","true"])

    def test_commands_and_admin(self):
        for op, body, expected in [
            ("doc_api", dict(class_name="X", method_name="Y"), ["doc","api","--class-name","X","--method-name","Y"]),
            ("doc_format", dict(search="wire"), ["doc","format","--search","wire"]),
            ("help", dict(command="session close"), ["session","close","--help"]),
            ("search", dict(query="invoke"), ["--search","invoke"]),
            ("mode_query", {}, ["mode","query"]), ("doctor", {}, ["doctor"]),
        ]:
            self.call(packet(op, **body))
            self.assertEqual(self.argv[-1], expected)
        self.opened()
        for op, body, expected in [
            ("functions", {}, ["functions","--session","S1"]),
            ("doc_external", dict(class_name="Tools"), ["doc","external","--session","S1","--class-name","Tools"]),
        ]:
            self.call(packet(op, session="S1", **body))
            self.assertEqual(self.argv[-1], expected)
        for req, expected in [
            (packet("activate", new_window=True), ["activate","--new-window","true"]),
            (packet("stop"), ["stop"]),
            (packet("mode_switch",target="offline"), ["mode","switch","--target","offline"]),
            (packet("session_abort",session="S1"), ["session","abort","--session","S1"])]:
            with self.assertRaises(ValueError):
                self.call(req)
            self.call(dict(req, approved=fingerprint(req)))
            self.assertEqual(self.argv[-1], expected)
        self.mode = "ONLINE"
        req = packet("mode_switch", target="offline")
        with self.assertRaises(ValueError):
            self.call(dict(req, approved=fingerprint(req)))

    def test_files_and_inner_business_failure(self):
        p = attach(packet("format_validate",file=REF,lenient=False,no_schema=True,max_problems=7),"sheet.esch2",b"source")
        reply = self.call(p)
        self.assertFalse(reply["valid"])
        self.assertFalse(Path(self.argv[-1][3]).exists())
        self.assertEqual(self.argv[-1][4:], ["--lenient","false","--no-schema","true","--max-problems","7"])
        self.opened()
        self.invoke_reply = dict(ok=True, value={"ok":False})
        result = self.call(attach(packet("invoke", session="S1", code_file=REF)))
        self.assertTrue(result["ok"])
        self.assertFalse(result["business_ok"])
        self.assertFalse(Path(self.argv[-1][-1]).exists())
        self.call(packet("session_close", session="S1", destroy=False))
        self.assertFalse(self.sessions)

    def test_timeout_refuses_replay_and_cleanup(self):
        index = self.opened()
        self.invoke_reply = dict(ok=False, error={"code":"REQUEST_TIMEOUT","cause":{"executionState":"running"}})
        p = packet("invoke",session="S1", code=READ)
        result = self.call(p)
        self.assertEqual(result["execution_state"], "unknown")
        self.assertEqual(result["error"]["cause"]["executionState"], "running")
        with self.assertRaises(ValueError):
            self.call(p)
        with self.assertRaises(ValueError):
            self.call(packet("session_close",session="S1"))
        self.assertFalse(self.call(packet("finish"))["ok"])
        self.assertTrue(index.exists())
        self.assertEqual(sum(x[0]=="invoke" for x in self.argv), 1)

    def test_grant_follows_project_revision(self):
        index = self.opened()
        revision = self.call(packet("prepare", session="S1"))["revision"]
        req = dict(packet("invoke",session="S1",code="return 7"),revision=revision)
        approved = dict(req, approved=fingerprint(req))
        for p in (dict(approved, body=dict(req["body"],code="return 8")),
                  dict(approved, body=dict(req["body"],args={"n":1})), dict(approved,revision="x")):
            with self.assertRaises(ValueError):
                self.call(p)
        self.connected = False
        with self.assertRaises(ValueError):
            self.call(approved)
        self.connected = True
        index.write_bytes(b"changed after approval")
        with self.assertRaises(ValueError):
            self.call(approved)
        self.assertFalse(any(args[0] == "invoke" for args in self.argv))


@unittest.skipUnless(os.name == 'posix', 'WSL journal uses POSIX permissions')
class JournalTests(Fixture):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "jobs"
        self.root.mkdir(mode=0o700)
        self.user, self.space, self.config = "10", "20", {}
        self.lock = threading.Lock()

    def invoke_cli(self, p):
        return self.call(p)

    def start(self, interactive=False):
        if interactive:
            self.permit({"levels": ["read", "session", "invoke", "admin"], "interactive_review": True})
        self.jobs = CLIJobs(self, self.root, self.lock)
        self.addCleanup(self.jobs.close)

    def permit(self, cfg):
        path = self.root / "access.json"
        path.write_text(json.dumps(cfg))
        path.chmod(0o600)

    def wait(self, key, status=None):
        until = time.monotonic() + 5
        while time.monotonic() < until:
            res = self.jobs.handle(dict(BASE, operation="cli_poll", request_id=key))
            if (status and res["state"] == status) or (not status and res["reply"]):
                return res
            time.sleep(.015)
        self.fail("timed out waiting for " + key)

    def test_unconfigured_desktop_only_exposes_detection(self):
        self.has_eda = False
        self.start()
        self.assertEqual(self.config["cli"], ["cli_detect"])
        with self.assertRaises(ValueError):
            self.jobs.handle(packet("doctor"))

    def test_permissions_and_noninteractive_policy(self):
        self.start()
        self.assertEqual(len(self.config["cli"]), 14)
        self.assertNotIn("cli_stop", self.config["cli"])
        for req in [packet("prepare", session="S1"), packet("activate"), packet("stop"),
                    dict(packet("doctor"), user="2"), dict(packet("doctor"),space="3")]:
            with self.assertRaises(ValueError):
                self.jobs.handle(req)
        forged = dict(packet("invoke", code="return 5", session="S1"), approved="forged")
        k = self.jobs.handle(forged)["request_id"]
        self.assertEqual(self.wait(k)["state"], "failed")
        self.assertFalse(self.argv)
        for override in [dict(task="1"),dict(user="3"),dict(space="2")]:
            with self.assertRaises(ValueError):
                self.jobs.handle({**BASE, **override, "operation":"cli_poll", "request_id":k})
        self.permit({"levels":["read"]})
        self.assertEqual(len(access(self.root)[0]), 8)
        with self.assertRaises(ValueError):
            self.jobs.handle(packet("open"))
        self.permit({"levels":["admin"]})
        self.assertFalse(access(self.root)[0])
        self.permit({"enabled":False})
        self.assertFalse(access(self.root)[0])
        self.permit({"levels":["all"]})
        with self.assertRaises(ValueError):
            access(self.root)

    def test_reviewed_invoke_is_idempotent_and_ack_frees_copy(self):
        self.start(True)
        self.assertEqual(len(self.config["cli"]), 18)
        index = self.opened()
        req = attach(packet("invoke",session="S1",code_file=REF,args={"boardName":"PCB1"},timeout=120000),
                     "batch.js", b"return __CLI__.args;")
        first = self.jobs.handle(req)["request_id"]
        self.wait(first,"review")
        review = json.loads((self.root / (first+".review")).read_text("utf8"))
        self.assertEqual(review["source"], "return __CLI__.args;")
        self.assertEqual(review["artifact_sha256"], req["artifact"]["sha256"])
        self.assertEqual(review["scope"], scope(req))
        self.assertEqual(review["digest"], fingerprint(dict(req,revision=review["revision"])))
        self.assertEqual(first,self.jobs.handle(req)["request_id"])
        (self.root / (first+".grant")).write_text(review["digest"])
        receipt = self.wait(first)
        self.assertEqual(receipt["state"],"completed")
        blob = receipt["reply"]["_project"]
        self.assertEqual(self.jobs.handle(req)["request_id"], first)
        self.assertEqual(sum(args[0]=="invoke" for args in self.argv), 1)
        command = next(args for args in self.argv if args[0]=="invoke")
        self.assertEqual(command[command.index("--args")+1],'{"boardName":"PCB1"}')
        self.assertEqual(command[command.index("--timeout")+1],"120000")
        self.assertFalse(self.call(packet("finish"))["ok"])
        self.assertTrue(index.exists())
        ack = dict(BASE,operation="cli_ack",request_id=first,session="S1",download="/api/test",
                   artifact_id="cf_"+"a"*32+"_"+first+"_0", sha256=hashlib.sha256(base64.b64decode(blob)).hexdigest())
        for field in ("artifact_id","session","sha256","task"):
            with self.assertRaises(ValueError):
                self.jobs.handle({**ack, field:"99"})
        self.assertTrue(self.jobs.handle(ack)["ok"])
        self.assertTrue(self.jobs.handle(ack)["ok"])
        reply = self.wait(first)["reply"]
        self.assertNotIn("_project", reply)
        self.assertEqual(reply["artifacts"],[ack["artifact_id"]])
        self.assertEqual(self.wait(self.jobs.handle(packet("finish"))["request_id"])["state"],"completed")
        self.assertFalse(index.exists())
        with self.assertRaises(ValueError):
            self.jobs.handle(req)

    def test_revoke_during_review(self):
        self.start(True)
        key = self.jobs.handle(packet("stop"))["request_id"]
        self.wait(key, "review")
        details = json.loads((self.root / (key+".review")).read_text("utf8"))
        self.permit({"levels":["read"]})
        (self.root / (key+".grant")).write_text(details["digest"])
        self.assertEqual(self.wait(key)["state"], "failed")
        self.assertFalse(self.argv)

    def test_cancel_and_full_queue(self):
        self.start(True)
        key = self.jobs.handle(packet("activate"))["request_id"]
        self.wait(key,"review")
        with self.lock:
            for _ in range(7):
                self.jobs.handle(packet("doctor"))
            with self.assertRaises(ValueError):
                self.jobs.handle(packet("doctor"))
            done = self.jobs.handle(packet("finish"))["request_id"]
        self.assertEqual(self.wait(done)["state"],"completed")
        self.assertEqual(self.wait(key)["state"],"failed")
        self.assertFalse(self.argv)

    def test_worker_restart_does_not_resubmit(self):
        req = packet("invoke",session="S1",code="return 1")
        digest = fingerprint(req)
        key = digest[:32]
        state = dict(id=key,digest=digest,scope=scope(req),state="running",operation="cli_invoke",updated=time.time())
        (self.root/(key+".json")).write_text(json.dumps(state))
        self.start(True)
        self.assertEqual(self.jobs.handle(req)["request_id"],key)
        self.assertEqual(self.wait(key)["state"],"unknown")
        self.assertFalse(self.argv)


if __name__ == "__main__":
    unittest.main()
