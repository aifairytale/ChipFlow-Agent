"""节点 5 构建门禁测试（离线；一个真实 build.js 集成用例）。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from chipflow.workflow import node5_build as n5
from chipflow.workflow.recipe_prepare import skill_dir
from chipflow.workflow.screenshot import ScreenshotRun

LCSC = "C42376977"
NODE_AVAILABLE = shutil.which("node") is not None
SKILL_AVAILABLE = (skill_dir() / "scripts" / "build.js").is_file()


@pytest.fixture(autouse=True)
def _disable_real_screenshot(monkeypatch):
    """单测不启动 EasyEDA 客户端：默认把截图替换成快速失败（只记录在报告里）。"""

    def fake_screenshot(project_dir, screenshot_dir, base):
        return ScreenshotRun(
            returncode=1,
            stdout="",
            stderr="screenshot disabled in unit tests",
            files=[],
            attempts=1,
        )

    monkeypatch.setattr(n5, "run_screenshot", fake_screenshot)


# ---------------------------------------------------------------------------
# 样例设计 / 报告
# ---------------------------------------------------------------------------
def design_with_geometry() -> dict:
    """最小可构建原理图：J1/R1/D1，与 eprj3 demo 的 blink 同构。"""
    return {
        "name": "node5-gate-test",
        "powers": {"GND": "down"},
        "blocks": [{"title": "TEST", "parts": ["J1", "R1", "D1"]}],
        "parts": [
            {
                "id": "J1",
                "symbol": {
                    "name": "HDR_2P_CTRL",
                    "designator": "J",
                    "pitch": 30,
                    "pins": ["1:CTRL", "2:GND"],
                },
                "footprint": {
                    "name": "HDR_2P",
                    "designator": "J",
                    "pads": [[1, -50, 0, 60, 60], [2, 50, 0, 60, 60]],
                    "outline": [-90, -50, 90, 50],
                },
                "name": "CTRL",
                "value": "CTRL",
                "pins": {"1": "CTRL", "2": "GND"},
            },
            {
                "id": "R1",
                "symbol": "RES",
                "footprint": "R0603",
                "value": "330R",
                "pins": {"1": "CTRL", "2": "LED_A"},
            },
            {
                "id": "D1",
                "symbol": "LED",
                "footprint": "LED0603",
                "value": "RED",
                "polarity": {"1": "+", "2": "-"},
                "pins": {"1": "LED_A", "2": "GND"},
            },
        ],
        "sch": {
            # J1 竖放（CTRL 在上、GND 在下），R1 / D1 两端整条引线各 200（L011 对称）。
            "place": {"J1": [300, 300, 90], "R1": [500, 300, 0], "D1": [740, 300, 0]},
            "wires": [
                {"net": "CTRL", "points": [[300, 280], [300, 300], [480, 300]]},
                {"net": "LED_A", "points": [[520, 300], [720, 300]]},
                {"net": "GND", "points": [[300, 320], [300, 360]]},
                {"net": "GND", "points": [[760, 300], [960, 300]]},
            ],
            "flags": [
                {"net": "GND", "at": [300, 360], "kind": "down"},
                {"net": "GND", "at": [960, 300], "kind": "down"},
            ],
        },
    }


def build_report(
    *,
    score: int = 100,
    validate_errors: int = 0,
    erc_errors: int = 0,
    intent_errors: int = 0,
    lint_errors: int = 0,
    lint_warnings: int = 0,
    audit_ok: bool = True,
    sch_errors: int = 0,
) -> dict:
    report: dict = {
        "name": "node5-gate-test",
        "schematic": {"parts": 3, "wires": 6},
        "validate": {
            "errors": [f"format {index}" for index in range(validate_errors)],
            "warnings": [],
        },
        "erc": {
            "errors": [
                {"id": "E001", "msg": f"pin floating {index}", "fix": "wire it"}
                for index in range(erc_errors)
            ],
            "warnings": [],
        },
        "intent": {
            "errors": [
                {"id": "I002", "msg": f"missing decoupling {index}", "fix": "add C"}
                for index in range(intent_errors)
            ],
            "warnings": [],
        },
        "lint": {
            "findings": [
                {
                    "code": "L001",
                    "level": "error",
                    "msg": "symbols overlap",
                    "fix": "move R1",
                }
            ]
            * lint_errors,
            "errors": lint_errors,
            "warnings": lint_warnings,
            "score": score,
        },
        "audit": {"ok": audit_ok, "missingPins": [] if audit_ok else ["U1.1"]},
    }
    if sch_errors:
        report["schDrc"] = {
            "passed": False,
            "counts": {"fatalError": 0, "error": sch_errors, "warn": 0},
            "total": sch_errors,
            "violations": [{"type": "NET", "message": "net conflict"}],
        }
    return report


class FakeRunner:
    """把给定报告写到 report_path，并返回对应退出码。"""

    def __init__(self, report: dict, returncode: int = 0):
        self.report = report
        self.returncode = returncode
        self.calls: list[tuple] = []

    def __call__(self, design_path, project_dir, report_path, base):
        self.calls.append((design_path, project_dir, report_path, base))
        project_dir.mkdir(parents=True, exist_ok=True)
        (project_dir / "node5-gate-test.eprj3").write_text("{}", encoding="utf-8")
        report_path.write_text(
            json.dumps(self.report, ensure_ascii=False), encoding="utf-8"
        )
        return n5.BuildRun(
            returncode=self.returncode,
            stdout="built",
            stderr="" if self.returncode == 0 else "gate failed",
            report_path=Path(report_path),
        )


class NoReportRunner:
    """build.js 没有写报告（validateDesign 失败 / 早期 die）。"""

    def __init__(self, returncode: int = 2):
        self.returncode = returncode
        self.calls = 0

    def __call__(self, design_path, project_dir, report_path, base):
        self.calls += 1
        project_dir.mkdir(parents=True, exist_ok=True)
        return n5.BuildRun(
            returncode=self.returncode,
            stdout="",
            stderr="sch.place: pin 1 not found",
            report_path=Path(report_path),
        )


def write_design(tmp_path: Path, design: dict | None = None) -> Path:
    path = tmp_path / "design.json"
    path.write_text(
        json.dumps(design or design_with_geometry(), ensure_ascii=False),
        encoding="utf-8",
    )
    return path


# ---------------------------------------------------------------------------
# 阈值与门禁判定
# ---------------------------------------------------------------------------
class TestEvaluate:
    def test_perfect_build_is_ok(self):
        evaluation = n5.evaluate(build_report(), attempt=1)
        assert evaluation["status"] == "ok"
        assert evaluation["score"] == 100
        assert evaluation["threshold"] == 100
        assert evaluation["errors_total"] == 0

    def test_only_one_retry_allowed(self):
        assert n5.MAX_ATTEMPTS == 2
        assert n5.threshold_for(1) == 100
        assert n5.threshold_for(2) == 0

    def test_lint_warning_blocks_first_attempt(self):
        evaluation = n5.evaluate(build_report(score=95, lint_warnings=1), attempt=1)
        assert evaluation["status"] == "redraw"
        assert evaluation["threshold"] == 100
        assert evaluation["gates"]["lint"]["ok"] is False

    def test_second_attempt_passes_without_lint_score(self):
        evaluation = n5.evaluate(
            build_report(score=60, lint_warnings=2), attempt=2
        )
        assert evaluation["threshold"] == 0
        assert evaluation["gates"]["lint"]["min_score"] == 0
        assert evaluation["gates"]["lint"]["ok"] is True
        assert evaluation["status"] == "ok"

    def test_error_still_blocks_second_attempt(self):
        evaluation = n5.evaluate(
            build_report(score=90, erc_errors=1), attempt=2, returncode=1
        )
        assert evaluation["status"] == "needs_human"
        assert evaluation["errors_total"] == 1
        assert evaluation["findings"][0]["gate"] == "erc"
        assert evaluation["findings"][0]["fix"] == "wire it"

    def test_second_failure_hands_to_human(self):
        evaluation = n5.evaluate(
            build_report(score=60, lint_errors=2), attempt=2, returncode=1
        )
        assert evaluation["status"] == "needs_human"
        assert "举手" in evaluation["error"]

    def test_first_attempt_failure_requests_redraw(self):
        evaluation = n5.evaluate(build_report(score=60, lint_warnings=2), attempt=1)
        assert evaluation["status"] == "redraw"

    def test_audit_mismatch_is_not_ok(self):
        evaluation = n5.evaluate(build_report(audit_ok=False), attempt=1)
        assert evaluation["status"] == "redraw"
        assert any(item["gate"] == "audit" for item in evaluation["findings"])

    def test_client_sch_drc_error_blocks(self):
        evaluation = n5.evaluate(build_report(sch_errors=1), attempt=1)
        assert evaluation["status"] == "redraw"
        assert evaluation["gates"]["schDrc"]["errors"] == 1

    def test_redraw_suggestions_carry_fixes(self):
        evaluation = n5.evaluate(
            build_report(score=90, lint_errors=1, erc_errors=1), attempt=1
        )
        text = "\n".join(evaluation["redraw_suggestions"])
        assert "move R1" in text
        assert "wire it" in text


# ---------------------------------------------------------------------------
# build() 编排
# ---------------------------------------------------------------------------
class TestBuild:
    def test_ok_writes_attempt_artifacts(self, tmp_path):
        design = write_design(tmp_path)
        out_dir = tmp_path / "node5"
        result = n5.build(
            {"lcsc": LCSC, "design_path": str(design), "out_dir": str(out_dir)},
            runner=FakeRunner(build_report()),
        )
        assert result["status"] == "ok"
        report_path = out_dir / LCSC / "build_attempt_1.json"
        assert report_path.is_file()
        report = json.loads(report_path.read_text(encoding="utf-8"))
        assert report["attempt"] == 1
        assert report["score"] == 100
        assert report["eprj3"].endswith(".eprj3")
        assert (Path(report["project_dir"]) / "design.json").is_file()

    def test_attempt_auto_increments(self, tmp_path):
        design = write_design(tmp_path)
        out_dir = tmp_path / "node5"
        lcsc_dir = out_dir / LCSC
        lcsc_dir.mkdir(parents=True)
        (lcsc_dir / "build_attempt_1.json").write_text("{}", encoding="utf-8")
        runner = FakeRunner(build_report())
        result = n5.build(
            {"lcsc": LCSC, "design_path": str(design), "out_dir": str(out_dir)},
            runner=runner,
        )
        assert result["attempt"] == 2
        assert (lcsc_dir / "build_attempt_2.json").is_file()
        assert runner.calls[0][1].name == "attempt_2"

    def test_redraw_keeps_report_and_suggestions(self, tmp_path):
        design = write_design(tmp_path)
        out_dir = tmp_path / "node5"
        result = n5.build(
            {"lcsc": LCSC, "design_path": str(design), "out_dir": str(out_dir)},
            runner=FakeRunner(build_report(score=90, lint_errors=1), returncode=1),
        )
        assert result["status"] == "redraw"
        report = json.loads(
            (out_dir / LCSC / "build_attempt_1.json").read_text(encoding="utf-8")
        )
        assert report["redraw_suggestions"]
        assert report["build"]["returncode"] == 1
        # 截图失败只记录，不改变构建门禁结论
        assert report["screenshots"] == []
        assert "screenshot disabled" in report["screenshot"]["error"]

    def test_build_takes_screenshot_for_node4_visual_check(self, tmp_path):
        design = write_design(tmp_path)
        out_dir = tmp_path / "node5"
        shot_calls: list[tuple] = []

        class FakeScreenshoter:
            def __call__(self, project_dir, screenshot_dir, base):
                shot_calls.append((project_dir, screenshot_dir, base))
                screenshot_dir.mkdir(parents=True, exist_ok=True)
                page = screenshot_dir / "P1.png"
                page.write_bytes(b"\x89PNG\r\n\x1a\n")
                return ScreenshotRun(
                    returncode=0,
                    stdout="ok",
                    stderr="",
                    files=[str(page.resolve())],
                    attempts=1,
                )

        result = n5.build(
            {"lcsc": LCSC, "design_path": str(design), "out_dir": str(out_dir)},
            runner=FakeRunner(build_report(score=90, lint_errors=1), returncode=1),
            screenshoter=FakeScreenshoter(),
        )
        assert result["status"] == "redraw"
        report = json.loads(
            (out_dir / LCSC / "build_attempt_1.json").read_text(encoding="utf-8")
        )
        assert len(shot_calls) == 1
        assert report["screenshots"] == [report["screenshots"][0]]
        assert Path(report["screenshots"][0]).is_file()
        assert report["screenshot"]["error"] == ""
        assert "回节点 4" in report["error"] and "不重画" in report["error"]
        assert "视觉自检" in report["error"]

    def test_missing_geometry_is_input_failure(self, tmp_path):
        design = write_design(tmp_path, {"name": "no-geometry", "parts": []})
        result = n5.build(
            {
                "lcsc": LCSC,
                "design_path": str(design),
                "out_dir": str(tmp_path / "node5"),
            },
            runner=FakeRunner(build_report()),
        )
        assert result["status"] == "failed"
        assert "sch" in result["error"]
        assert not (tmp_path / "node5" / LCSC / "build_attempt_1.json").exists()

    def test_missing_design_is_input_failure(self, tmp_path):
        result = n5.build(
            {
                "lcsc": LCSC,
                "design_path": str(tmp_path / "missing.json"),
                "out_dir": str(tmp_path / "node5"),
            },
            runner=FakeRunner(build_report()),
        )
        assert result["status"] == "failed"
        assert "design.json" in result["error"]

    def test_attempt_limit_writes_exhausted(self, tmp_path):
        design = write_design(tmp_path)
        out_dir = tmp_path / "node5"
        lcsc_dir = out_dir / LCSC
        lcsc_dir.mkdir(parents=True)
        for attempt in range(1, n5.MAX_ATTEMPTS + 1):
            (lcsc_dir / f"build_attempt_{attempt}.json").write_text(
                "{}", encoding="utf-8"
            )
        result = n5.build(
            {"lcsc": LCSC, "design_path": str(design), "out_dir": str(out_dir)},
            runner=FakeRunner(build_report()),
        )
        assert result["status"] == "needs_human"
        assert (lcsc_dir / "build_exhausted.json").is_file()

    def test_second_build_failure_hands_to_human(self, tmp_path):
        design = write_design(tmp_path)
        out_dir = tmp_path / "node5"
        result = n5.build(
            {
                "lcsc": LCSC,
                "design_path": str(design),
                "out_dir": str(out_dir),
            },
            runner=FakeRunner(build_report(score=60, erc_errors=1), returncode=1),
            attempt_override=2,
        )
        assert result["status"] == "needs_human"

    def test_second_build_passes_with_low_lint_score(self, tmp_path):
        design = write_design(tmp_path)
        out_dir = tmp_path / "node5"
        result = n5.build(
            {
                "lcsc": LCSC,
                "design_path": str(design),
                "out_dir": str(out_dir),
            },
            runner=FakeRunner(build_report(score=60, lint_warnings=2)),
            attempt_override=2,
        )
        assert result["status"] == "ok"
        report = result["build_report"]
        assert report["attempt"] == 2
        assert report["max_attempts"] == 2
        assert report["threshold"] == 0
        assert report["errors_total"] == 0

    def test_design_validation_failure_is_redraw_and_consumes_attempt(self, tmp_path):
        design = write_design(tmp_path)
        out_dir = tmp_path / "node5"
        result = n5.build(
            {"lcsc": LCSC, "design_path": str(design), "out_dir": str(out_dir)},
            runner=NoReportRunner(returncode=2),
        )
        assert result["status"] == "redraw"
        report = json.loads(
            (out_dir / LCSC / "build_attempt_1.json").read_text(encoding="utf-8")
        )
        assert report["findings"][0]["gate"] == "validate"
        assert report["redraw_suggestions"]
        assert (out_dir / LCSC / "build_attempt_1.json").is_file()


# ---------------------------------------------------------------------------
# 图面文字规则：器件只显示值（无值不显示），隐藏网络名
# ---------------------------------------------------------------------------
def _esch_line(head: dict, body: dict) -> str:
    return (
        json.dumps(head, ensure_ascii=False, separators=(",", ":"))
        + "||"
        + (json.dumps(body, ensure_ascii=False, separators=(",", ":")) if body else "")
        + "|"
    )


def _read_esch(path: Path) -> list[tuple[dict, dict]]:
    records: list[tuple[dict, dict]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if "||" not in line:
            continue
        head_text, body_text = line.split("||", 1)
        raw = body_text.rstrip("|")
        records.append(
            (json.loads(head_text), json.loads(raw) if raw.strip() else {})
        )
    return records


def test_display_rules_show_part_value_and_hide_net_names(tmp_path):
    project = tmp_path / "proj.eprj3"
    sch = project / "sch" / "Schematic1" / "P1.esch2"
    sch.parent.mkdir(parents=True)
    records = [
        ({"type": "COMPONENT", "ticket": 1, "id": "comp-r1"}, {}),
        ({"type": "ATTR", "ticket": 2, "id": "a1"}, {
            "key": "Designator", "value": "R1", "parentId": "comp-r1",
            "valueVisible": True,
        }),
        ({"type": "ATTR", "ticket": 3, "id": "a2"}, {
            "key": "Name", "value": "0603WAF1003T5E", "parentId": "comp-r1",
            "valueVisible": True,
        }),
        ({"type": "ATTR", "ticket": 4, "id": "a3"}, {
            "key": "Value", "value": None, "parentId": "comp-r1",
        }),
        ({"type": "COMPONENT", "ticket": 5, "id": "comp-r2"}, {}),
        ({"type": "ATTR", "ticket": 6, "id": "a4"}, {
            "key": "Designator", "value": "R2", "parentId": "comp-r2",
            "valueVisible": True,
        }),
        ({"type": "ATTR", "ticket": 7, "id": "a5"}, {
            "key": "Name", "value": "RC0603F1000T5E", "parentId": "comp-r2",
            "valueVisible": True,
        }),
        ({"type": "COMPONENT", "ticket": 8, "id": "flag-vin"}, {}),
        ({"type": "ATTR", "ticket": 9, "id": "a6"}, {
            "key": "Name", "value": "VIN", "parentId": "flag-vin",
            "valueVisible": True,
        }),
        ({"type": "WIRE", "ticket": 10, "id": "wire-sw"}, {}),
        ({"type": "ATTR", "ticket": 11, "id": "a7"}, {
            "key": "NET", "value": "SW", "parentId": "wire-sw",
            "valueVisible": False, "color": None,
        }),
    ]
    sch.write_text(
        "\n".join(_esch_line(head, body) for head, body in records) + "\n",
        encoding="utf-8",
    )
    design = {
        "parts": [
            {"id": "R1", "value": "100k"},
            {"id": "R2"},
        ]
    }
    result = n5.apply_display_rules(project, design)
    assert result == {"files": 1, "patched": 1}

    by_id = {
        (body.get("key"), body.get("parentId")): body
        for _head, body in _read_esch(sch)
        if _head.get("type") == "ATTR"
    }
    r1_name = by_id[("Name", "comp-r1")]
    assert r1_name["value"] == "100k"
    assert r1_name["valueVisible"] is True
    assert r1_name["keyVisible"] is False
    r2_name = by_id[("Name", "comp-r2")]
    assert r2_name["value"] == ""
    assert r2_name["valueVisible"] is False
    flag_name = by_id[("Name", "flag-vin")]
    assert flag_name["value"] == ""
    assert flag_name["valueVisible"] is False
    assert by_id[("Value", "comp-r1")]["valueVisible"] is False
    net = by_id[("NET", "wire-sw")]
    assert net["value"] == "SW"
    assert net["valueVisible"] is False
    assert net["color"] == "#FFFFFF"


def test_display_rules_noop_without_schematic_files(tmp_path):
    assert n5.apply_display_rules(tmp_path, {"parts": []}) == {
        "files": 0,
        "patched": 0,
    }


# ---------------------------------------------------------------------------
# 真实 build.js 集成（离线可构建的最小原理图）
# ---------------------------------------------------------------------------
@pytest.mark.skipif(
    not (NODE_AVAILABLE and SKILL_AVAILABLE), reason="需要 node 与 easyeda-eprj3-skill"
)
def test_real_build_js_on_minimal_schematic(tmp_path):
    design = write_design(tmp_path)
    out_dir = tmp_path / "node5"
    result = n5.build(
        {"lcsc": LCSC, "design_path": str(design), "out_dir": str(out_dir)}
    )
    assert result["status"] == "ok", result.get("error")
    report = result["build_report"]
    assert report["score"] == 100
    assert report["gates"]["validate"]["errors"] == 0
    assert report["gates"]["erc"]["errors"] == 0
    assert report["gates"]["lint"]["errors"] == 0
    assert Path(report["eprj3"]).is_file()
