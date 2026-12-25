"""Run offline using unittest. Set EPRJ3_PACKAGE for real Windows script integration."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import unittest
import zipfile

from eprj3 import check_request, prepare, public_log, verdict
import runner
from eprj3_catalog import GROUPS, TOOLS, parameters
from native_policy import load_rules, validate_entry
import windows_runtime

HERE = Path(__file__).resolve().parent
POLICY = HERE / "easyeda-policy.json"
PACKAGE = os.getenv("EPRJ3_PACKAGE")


class Contract(unittest.TestCase):
    def setUp(self):
        pkg = io.BytesIO()
        with zipfile.ZipFile(pkg, "w") as z:
            z.writestr("skill/SKILL.md", "test")
        self.rules = {hashlib.sha256(pkg.getvalue()).hexdigest(): {
            "name": "easyeda-eprj3", "scripts": [], "eda": True, "eprj3_plugin": True}}
        self.req = dict(operation="eprj3", archive=base64.b64encode(pkg.getvalue()).decode(), root="skill/")

    def plan(self, req, eda):
        return prepare(req, check_request(req, self.rules), eda)

    def test_all_bindings(self):
        self.assertEqual([sum(t.group == g for t in TOOLS.values()) for g in GROUPS], [10, 12, 8, 4, 12, 8])
        self.assertEqual({t.id for t in TOOLS.values()}, set(range(9870001, 9870055)))
        for name, t in TOOLS.items():
            with self.subTest(tool=name):
                schema = parameters(t)
                if t.mode == "artifact":
                    self.assertEqual(name, "artifact_read")
                    self.assertFalse(t.script)
                    with self.assertRaises(ValueError):
                        self.plan(dict(self.req, tool=name), True)
                    continue
                body = {}
                for k in schema.get("required", []):
                    prop = schema["properties"][k]
                    body[k] = {"requirement": "{}", "design": "{}", "project": "a"*32}.get(
                        k, 1 if prop["type"] == "number" else prop.get("enum", ["test"])[0])
                if name in ("part_search", "part_pins"):
                    body["lcsc"] = "C123"
                if name.startswith("refdes_"):
                    body["pcb"] = "PCB1"
                plan = self.plan(dict(self.req, tool=name, body=body, snapshot="test",
                                    script="evil", args=["--gen"], outputs=["scripts"]), True)
                self.assertEqual(plan["script"], t.script)
                self.assertFalse(set(plan["args"]) & {"--gen", "--cli", "--exec", "run", "--force"})
                self.assertNotIn("scripts", plan["outputs"])
                if t.command:
                    self.assertEqual(plan["args"][0], t.command)
                if t.mode == "edit":
                    self.assertEqual(plan["outputs"], ["inputs/work/project"])
                if t.mode == "create":
                    self.assertIn("outputs/project", plan["args"])

    def test_privilege_and_input_boundaries(self):
        for name, body in [
            ("run", {}), ("project_init", {"name": "../bad"}), ("project_init", {"board_w": True}),
            ("project_init", {"panel": "false"}), ("project_init", {"name": "COM1"}),
            ("intake_check", {"requirement": "[]"}), ("project_build", {"design": '{"pcbName":"../bad"}'}),
            ("design_geometry", {"design": '{"__proto__":{"a":"b"}}'}),
            ("library_list", {"dir": "D:/Projects"}), ("client_status", {"args": ["run"]}),
            ("part_search", {"q": "--cli"}), ("part_search", {"limit": 51, "q": "led"}),
            ("recipe_show", {"recipe": "../package"}), ("recipe_apply", {"params": "__proto__=1", "recipe": "x"}),
            ("pcb_route", {"project": "a"*32}), ("pcb_drc", {"project": "project.zip"}),
        ]:
            with self.subTest(name=name, body=body), self.assertRaises(ValueError):
                self.plan(dict(self.req, tool=name, body=body), True)
        with self.assertRaises(ValueError):
            self.plan(dict(self.req, tool="client_status"), None)
        with self.assertRaises(ValueError):
            validate_entry(dict(self.req, script="scripts/add-symbol.js"), self.rules)
        next(iter(self.rules.values()))["eprj3_plugin"] = False
        with self.assertRaises(ValueError):
            self.plan(dict(self.req, tool="recipe_list"), True)

    def test_public_log(self):
        eda = Path("/Program Files/EDA/eda.exe")
        sample = json.dumps({"out": str(runner.ROOT / "outputs" / "netlist.json"), "bin": str(eda)})
        public = json.loads(public_log(sample, eda))
        self.assertEqual(public["bin"], "eda.exe")
        self.assertEqual(Path(public["out"]).as_posix(), "outputs/netlist.json")
        self.assertNotIn(str(runner.ROOT), public_log("wrote " + str(runner.ROOT / "outputs")))

    def test_inner_status(self):
        for name, code, parsed, expected in [
            ("intake_check", 1, {"ready": False}, "needs_input"),
            ("net_compare", 1, {"match": False}, "failed_check"),
            ("pcb_drc", 1, None, "error"),
            ("pcb_route", 0, {"ok": True, "value": {"saved": True, "routed": False}}, "error"),
            ("pcb_route", 0, {"ok": True, "value": {"saved": True, "routed": True,
                 "result": {"success": True, "failedNets": ["LINK", "RETURN"]}}}, "failed_check"),
            ("pcb_route", 0, {"ok": True, "value": {"saved": True, "routed": True,
                 "result": {"success": True, "totalNetsCount": 3, "successNetsCount": 2}}}, "failed_check"),
            ("pcb_route", 0, {"ok": True, "value": {"saved": True, "routed": True,
                 "result": {"success": True, "totalNetsCount": 3, "successNetsCount": 3}}}, "ok"),
            ("pcb_pour", 0, {"ok": True, "value": {"saved": True, "pours": [{"filled": False}]}}, "failed_check"),
            ("pcb_pour", 0, {"ok": True, "value": {"saved": True, "pours": [{"filled": True}]}}, "ok"),
            ("client_sch_drc", 1, {"ok": True, "value": {"passed": False, "total": 1}}, "failed_check"),
            ("project_screenshot", 0, {"ok": True, "value": {"files": []}}, "error"),
        ]:
            self.assertEqual(verdict(TOOLS[name], code, "", parsed), expected, name)


@unittest.skipUnless(PACKAGE and os.name == "nt", "Set EPRJ3_PACKAGE on Windows for script integration")
class WindowsScripts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = Path(PACKAGE).read_bytes()
        cls.archive = base64.b64encode(raw).decode()
        cls.rules = load_rules(POLICY)
        cls.node = Path(shutil.which("node"))
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            cls.root = next(s[:-8] for s in z.namelist() if s.endswith("/SKILL.md"))
            cls.design = z.read(cls.root + "test/fixtures/ai-resistor-link.json").decode()
            cls.fp = json.loads(z.read(cls.root + "templates/library/footprint/R0603.json"))["footprintDoc"]
            for t in TOOLS.values():
                if t.script and cls.root + t.script not in z.namelist():
                    raise ValueError(t.script)

    def setUp(self):
        self.snapshot = None
        self.eda = None

    def call(self, tool, /, expected="ok", **body):
        if "project!" in TOOLS[tool].fields:
            body["project"] = "a"*32
        packet = dict(tool=tool, operation="eprj3", body=body, archive=self.archive,
                      root=self.root, snapshot=self.snapshot)
        result = windows_runtime.run(packet, self.node, self.eda, self.rules)
        expected = (expected,) if isinstance(expected, str) else expected
        self.assertIn(result["status"], expected, (tool, result["stdout"][:200], result["stderr"][:400]))
        self.status = result["status"]
        files = {f["name"]: f["data"] for f in result["files"]}
        if TOOLS[tool].mode in ("create", "edit") and self.status in {"ok", "failed_check"}:
            self.assertIn("project.zip", files)
            self.snapshot = files["project.zip"]
        return result["stdout"], files

    def test_design(self):
        form, _ = self.call("intake_template")
        self.call("intake_fields")
        self.call("intake_check", requirement=form, expected="needs_input")
        self.call("intake_resolve", requirement="{}", expected="needs_input")
        _, files = self.call("intake_resolve", requirement='{"function":"LED indicator","power":{"input":"5V USB"}}',
                             recipes="led-indicator")
        self.assertIn("design.json", files)
        recipes, _ = self.call("recipe_list")
        self.assertEqual(len(json.loads(recipes)), 18)
        _, files = self.call("recipe_show", recipe="led-indicator")
        design = base64.b64decode(files["design.json"]).decode()
        _, files = self.call("recipe_apply", recipe="led-indicator")
        self.assertIn("design.json", files)
        self.call("design_intent", design=design)
        self.call("fix_preview", design=design)
        self.call("fix_copy", design=design)
        _, files = self.call("design_geometry", design=self.design)
        self.call("layout_review", design=self.design, geometry=base64.b64decode(files["geometry.json"]).decode())

    def test_build_review_and_report(self):
        _, files = self.call("project_build", design=self.design)
        report = base64.b64decode(files["report.json"]).decode()
        self.call("project_validate")
        self.call("net_compare")
        self.call("netlist_read", from_pcb=True)
        self.call("netlist_audit", design=self.design)
        self.call("pcb_drc")
        self.call("sch_erc")
        self.call("pcb_padcheck")
        self.call("layout_lint")
        _, files = self.call("project_report", design=self.design, report=report)
        self.assertIn("project-report.md", files)
        _, files = self.call("board_pipeline", design=self.design)
        for name in ("build.json", "audit.json", "project-report.md"):
            self.assertIn(name, files)
            self.assertNotIn(b"\\\\Temp\\\\chipflow-", base64.b64decode(files[name]))

    @unittest.skipUnless(os.getenv("EPRJ3_CLIENT"), "Set EPRJ3_CLIENT to the Windows EDA executable")
    def test_client(self):
        self.eda = Path(os.environ["EPRJ3_CLIENT"])
        info, _ = self.call("client_status")
        self.assertTrue(json.loads(info)["value"]["connected"])
        self.assertNotIn(str(self.eda.parent), json.loads(info)["value"]["bin"])
        found, _ = self.call("part_search", lcsc="C25804", limit=1)
        self.assertEqual(json.loads(found)["value"]["items"][0]["supplierId"], "C25804")
        pins, _ = self.call("part_pins", lcsc="C25804")
        self.assertEqual(json.loads(pins)["value"]["pinCount"], 2)
        self.call("project_build", design=self.design)
        _, screens = self.call("project_screenshot", doc="sch", page=1)
        self.assertTrue(base64.b64decode(screens["sch-1.png"]).startswith(b"\x89PNG"))
        self.call("client_sch_drc")
        stats, files = self.call("client_netlist")
        self.assertEqual(json.loads(stats)["value"]["nets"], 2)
        self.assertIn("netlist.json", files)
        self.call("pcb_collision")

        design = json.loads(self.design)
        design["pcb"].update(tracks=[], vias=[])
        self.call("project_build", design=json.dumps(design), expected="failed_check")
        initial = self.snapshot
        for tool, opts in [("pcb_route", {}), ("pcb_pour", dict(net="RETURN", outline="5,5,495,345", layers="1,2"))]:
            with self.subTest(tool=tool):
                self.snapshot = initial
                text, _ = self.call(tool, expected=("ok", "failed_check"), **opts)
                state = json.loads(text)["value"]
                self.assertTrue(state["saved"])
                if tool == "pcb_route":
                    details = state["result"]
                    passed = (details["success"] and not details["failedNets"]
                              and details["totalNetsCount"] == details["successNetsCount"])
                else:
                    passed = all(p["filled"] for p in state["pours"])
                self.assertEqual(self.status, "ok" if passed else "failed_check")
                self.call("project_validate")
                self.call("net_compare")
                self.call("pcb_drc", expected=("ok", "failed_check"))

    def test_incremental_authoring(self):
        self.call("project_init", name="coze-test", board_w=800)
        initial = self.snapshot
        sheet = dict(sch="Schematic1", sheet="P1")
        self.call("library_list")
        self.call("library_show", name="RES")
        self.call("library_power", net="VTEST3")
        self.call("library_port", net="SIG")
        self.call("symbol_create", name="CF_TEST", pins="1:IN;2:OUT")
        self.call("footprint_create", name="CF_FOOTPRINT", pads="1:0:0:40:40;2:80:0:40:40")
        doc = self.fp
        elibu = "\n".join([doc[0], doc[1].replace("R0603", "CF_0603"), doc[0], *doc[2:]])
        self.call("library_import", elibu=elibu)
        self.call("library_show", name="CF_0603", project="a"*32)
        self.call("sch_place", **sheet, x=200, y=-200, symbol="RES", footprint="R0603", refdes="R1")
        pts, _ = self.call("sch_pin_points", **sheet)
        self.assertEqual(len(json.loads(pts)), 2)
        self.call("sch_wire", **sheet, segs="220,-200,400,-200")
        self.call("sch_label", **sheet, at="220,-200", net="VIN")
        self.call("sch_text", **sheet, value="测试", x=45, y=-100)
        self.call("sch_shape", **sheet, shape="rect", x1=200, y1=-200, x2=300, y2=-300)
        self.call("pcb_place", pcb="PCB1", symbol="RES", footprint="R0603", x=300, y=400, refdes="R1", nets="1:VCC,2:GND")
        self.call("pcb_shape", pcb="PCB1", shape="rect", x=20, y=20, w=200, h=100)
        self.call("pcb_text", pcb="PCB1", x=110, y=260, value="REV A")
        self.call("pcb_keepout", pcb="PCB1", shape="rect", prohibit="TRACK", x=120, y=180, w=50, h=40)
        self.call("refdes_set", **sheet, designator="R1", value="R2")
        self.call("refdes_renumber", **sheet, prefix="R", start=1)
        self.call("net_compare", expected="failed_check")
        self.call("project_validate")
        self.assertNotEqual(initial, self.snapshot)
        staged = self.snapshot
        self.call("project_finalize")
        for snapshot, staged_files in [(staged, True), (self.snapshot, False)]:
            with zipfile.ZipFile(io.BytesIO(base64.b64decode(snapshot))) as z:
                self.assertEqual(any(p.startswith("project/.tmp/") for p in z.namelist()), staged_files)
        self.call("project_validate")
        self.snapshot = initial
        self.call("project_validate")


if __name__ == "__main__":
    unittest.main()
