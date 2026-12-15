"""节点 4 原理图几何绘制 / 计划校验 / 单次调用测试（离线，不调真实模型）。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from chipflow.workflow import node4_schematic as n4

LCSC = "C0000001"
NODE_AVAILABLE = shutil.which("node") is not None
SKILL_AVAILABLE = NODE_AVAILABLE and (n4.skill_dir() / "scripts" / "build.js").is_file()
REAL_BUILD = pytest.mark.skipif(
    not SKILL_AVAILABLE, reason="需要 node + easyeda-eprj3 skill 才能跑 build.js"
)


@pytest.fixture(autouse=True)
def _disable_visual_checks(monkeypatch):
    """默认关闭视觉自检，避免单测依赖 EDA 客户端；视觉用例自己开启。"""
    monkeypatch.setenv(n4.NODE4_VISUAL_CHECK_ENV, "0")


def design_2part() -> dict:
    return {
        "name": "node4-smoke",
        "parts": [
            {
                "id": "C1",
                "symbol": "CAP",
                "footprint": "C0603",
                "value": "10uF",
                "pins": {"1": "VIN", "2": "GND"},
            },
            {
                "id": "R1",
                "symbol": "RES",
                "footprint": "R0603",
                "value": "100k",
                "pins": {"1": "VIN", "2": "GND"},
            },
        ],
        "blocks": [{"title": "INPUT", "parts": ["C1", "R1"]}],
        "powers": {"VIN": "up", "GND": "down"},
    }


def datasheet_stub() -> dict:
    return {
        "part": {"lcsc": LCSC, "mfr_pn": "TEST", "topology": "buck"},
        "pins": [
            {"num": "1", "name": "VIN", "type": "power"},
            {"num": "2", "name": "GND", "type": "ground"},
        ],
        "app_circuit": {"components": [], "description": "test"},
        "conflicts": [],
        "missing": [],
    }


PLACE_OK = {
    "place": {"C1": [200, 400, 0], "R1": [300, 500, 0]},
    "frames": {"1": [100, 300, 400, 600]},
    "notes": ["输入器件放在左侧"],
}

WIRE_OK = {
    "wires": [
        {"net": "VIN", "points": [[180, 400], [180, 500], [280, 500]]},
        {"net": "GND", "points": [[220, 400], [220, 550], [320, 550], [320, 500]]},
    ],
    "flags": [
        {"net": "VIN", "at": [180, 400], "kind": "up"},
        {"net": "GND", "at": [220, 400], "kind": "down"},
    ],
    "ports": [],
    "notes": [],
}

# 合并后的一次输出：place + frames + wires + flags + ports + notes。
DRAW_OK = {
    "place": PLACE_OK["place"],
    "frames": PLACE_OK["frames"],
    "wires": WIRE_OK["wires"],
    "flags": WIRE_OK["flags"],
    "ports": WIRE_OK["ports"],
    "notes": PLACE_OK["notes"] + WIRE_OK["notes"],
}


class FakeRunner:
    """按顺序返回预置的合并输出（place + frames + wires）。"""

    def __init__(self, replies: list[dict | str]) -> None:
        self.replies = list(replies)
        self.calls: list[str] = []

    @staticmethod
    def _render(reply: dict | str) -> str:
        return reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)

    def __call__(self, system_prompt: str, user_prompt: str, work_dir: Path) -> str:
        assert "布局布线工程师" in system_prompt
        self.calls.append(user_prompt)
        return self._render(self.replies.pop(0))


def make_inputs(tmp_path: Path, design: dict | None = None) -> tuple[dict, Path, Path]:
    work = tmp_path / "work" / "node3" / LCSC
    work.mkdir(parents=True)
    design_path = work / "design.json"
    design_path.write_text(
        json.dumps(design or design_2part(), ensure_ascii=False), encoding="utf-8"
    )
    (work / "datasheet.json").write_text(
        json.dumps(datasheet_stub(), ensure_ascii=False), encoding="utf-8"
    )
    (work / "requirement.json").write_text(
        json.dumps({"lcsc": LCSC, "requirement": "12V to 5V 2A DCDC"}),
        encoding="utf-8",
    )
    state = {"lcsc": LCSC, "design_path": str(design_path)}
    return state, design_path, tmp_path / "work" / "node4" / LCSC


def geometry_for_wire(design: dict | None = None) -> dict:
    """与 PLACE_OK 对应的 sheetAt，用于纯单测。"""
    design = design or design_2part()
    return {
        "units": {"pcb": "mil", "schematic": "sheet units"},
        "parts": [
            {
                "ref": "C1",
                "bbox": {"x1": -10, "y1": -8, "x2": 10, "y2": 8},
                "place": [200, 400, 0],
                "pins": [
                    {"num": "1", "name": "1", "net": "VIN", "at": [-20, 0], "sheetAt": [180, 400]},
                    {"num": "2", "name": "2", "net": "GND", "at": [20, 0], "sheetAt": [220, 400]},
                ],
            },
            {
                "ref": "R1",
                "bbox": {"x1": -10, "y1": -4, "x2": 10, "y2": 4},
                "place": [300, 500, 0],
                "pins": [
                    {"num": "1", "name": "1", "net": "VIN", "at": [-20, 0], "sheetAt": [280, 500]},
                    {"num": "2", "name": "2", "net": "GND", "at": [20, 0], "sheetAt": [320, 500]},
                ],
            },
        ],
        "footprints": [],
    }


def geometry_base_for_place() -> dict:
    base = geometry_for_wire()
    for part in base["parts"]:
        for pin in part["pins"]:
            pin.pop("sheetAt", None)
    return base


# ---------------------------------------------------------------------------
# 计划校验
# ---------------------------------------------------------------------------
def test_validate_place_plan_ok() -> None:
    errors = n4.validate_place_plan(
        PLACE_OK, design_2part(), geometry_base_for_place()
    )
    assert errors == []


def test_validate_place_plan_missing_part_and_wires() -> None:
    errors = n4.validate_place_plan(
        {"place": {"C1": [200, 400, 0]}, "frames": {"1": [100, 300, 400, 600]}, "wires": []},
        design_2part(),
        geometry_base_for_place(),
    )
    assert any("只能输出 place/frames/notes" in error for error in errors)


def test_validate_place_plan_frame_must_contain_part() -> None:
    plan = {
        "place": {"C1": [200, 400, 0], "R1": [300, 500, 0]},
        "frames": {"1": [100, 300, 250, 600]},
    }
    errors = n4.validate_place_plan(plan, design_2part(), geometry_base_for_place())
    assert any("没有完全包住 R1" in error for error in errors)


def test_validate_place_plan_requires_every_block_frame() -> None:
    plan = {"place": PLACE_OK["place"], "frames": {}}
    errors = n4.validate_place_plan(plan, design_2part(), geometry_base_for_place())
    assert any("frames 缺少 block 框" in error for error in errors)


def test_validate_place_plan_requires_on_grid_origin() -> None:
    plan = {
        "place": {"C1": [205, 400, 0], "R1": [300, 500, 0]},
        "frames": {"1": [100, 300, 400, 600]},
    }
    errors = n4.validate_place_plan(plan, design_2part(), geometry_base_for_place())
    assert any("不在 10 mil 栅格" in error for error in errors)


def test_validate_draw_plan_accepts_fused_place_and_wires() -> None:
    errors = n4.validate_draw_plan(DRAW_OK, design_2part(), geometry_base_for_place())
    assert errors == []


def test_validate_draw_plan_requires_wires() -> None:
    plan = {
        "place": PLACE_OK["place"],
        "frames": PLACE_OK["frames"],
        "notes": [],
    }
    errors = n4.validate_draw_plan(plan, design_2part(), geometry_base_for_place())
    assert any("缺少 wires" in error for error in errors)


def test_validate_draw_plan_rejects_extra_geometry_fields() -> None:
    plan = {**DRAW_OK, "pcb": {}}
    errors = n4.validate_draw_plan(plan, design_2part(), geometry_base_for_place())
    assert any("多余字段" in error for error in errors)


def test_validate_wire_plan_rejects_diagonal_and_unknown_net() -> None:
    plan = {
        "wires": [
            {"net": "VIN", "points": [[180, 400], [280, 500]]},
            {"net": "NOPE", "points": [[0, 0], [10, 0]]},
        ]
    }
    errors = n4.validate_wire_plan(plan, design_2part())
    assert any("不是正交导线" in error for error in errors)
    assert any("NOPE" in error for error in errors)


def test_validate_wire_plan_rejects_zero_length_segment() -> None:
    plan = {"wires": [{"net": "VIN", "points": [[180, 400], [180, 400]]}]}
    errors = n4.validate_wire_plan(plan, design_2part())
    assert any("长度为零" in error for error in errors)


def test_validate_wire_plan_accepts_flags_and_ports() -> None:
    assert n4.validate_wire_plan(WIRE_OK, design_2part()) == []


def test_compare_netlist_catches_uncovered_pin() -> None:
    plan = {
        "wires": [{"net": "VIN", "points": [[180, 400], [280, 500]]}],
        "flags": [],
    }
    errors = n4.compare_netlist(design_2part(), plan, geometry_for_wire())
    assert any("C1.2" in error for error in errors)
    assert any("R1.2" in error for error in errors)


def test_compare_netlist_ok() -> None:
    assert n4.compare_netlist(design_2part(), WIRE_OK, geometry_for_wire()) == []


def test_find_pin_collisions_detects_wire_through_other_net_pin() -> None:
    geometry = geometry_for_wire()
    # C1.2 (GND) 在 (220,400)，让 VIN 导线从它上面经过
    plan = {
        "wires": [
            {"net": "VIN", "points": [[180, 400], [180, 500], [240, 500], [240, 400]]}
        ]
    }
    errors = n4.find_pin_collisions(design_2part(), plan, geometry)
    # 该路径不经过 GND 引脚；换一条会经过的
    assert errors == []
    bad = {"wires": [{"net": "VIN", "points": [[180, 400], [220, 400], [220, 500]]}]}
    errors = n4.find_pin_collisions(design_2part(), bad, geometry)
    assert any("C1.2" in error for error in errors)


def test_find_pin_collisions_ignores_same_net_pins() -> None:
    geometry = geometry_for_wire()
    plan = {"wires": [{"net": "VIN", "points": [[180, 400], [280, 500]]}]}
    # 斜线不是本函数的职责；同网引脚不应报碰撞
    assert n4.find_pin_collisions(design_2part(), plan, geometry) == []


def test_merge_placement_does_not_mutate_input() -> None:
    design = design_2part()
    merged = n4.merge_placement(design, PLACE_OK)
    assert "sch" not in design
    assert merged["sch"]["place"]["C1"] == [200, 400, 0]
    assert merged["sch"]["frames"]["1"] == [100, 300, 400, 600]


def test_merge_wiring_keeps_place_and_frames() -> None:
    placed = n4.merge_placement(design_2part(), PLACE_OK)
    merged = n4.merge_wiring(placed, WIRE_OK)
    assert merged["sch"]["place"] == PLACE_OK["place"]
    assert merged["sch"]["frames"] == PLACE_OK["frames"]
    assert len(merged["sch"]["wires"]) == 2
    assert merged["sch"]["flags"] == WIRE_OK["flags"]


def test_merge_wiring_removes_all_net_labels() -> None:
    """三区合并后删掉网络标签：所有 wire 的 label 都必须是 false。"""
    placed = n4.merge_placement(design_2part(), PLACE_OK)
    plan = {
        "wires": [
            {"net": "VIN", "points": [[180, 400], [180, 500], [280, 500]], "label": True},
            {"net": "GND", "points": [[220, 400], [220, 550], [320, 550], [320, 500]], "label": True},
        ],
        "flags": [{"net": "VIN", "at": [180, 400], "kind": "up"}],
        "ports": [],
    }
    merged = n4.merge_wiring(placed, plan)
    assert all(wire["label"] is False for wire in merged["sch"]["wires"])


def test_prompts_are_concise_and_keep_output_contract() -> None:
    """精简提示词：主器件中心辐射式布局 + 开卷门禁 + 联网/读图/自检 + 完整输出契约。"""
    prompt = n4.NODE4_SYSTEM_PROMPT
    for text in (
        "资深的电路原理图布局布线工程师",
        "L001–L011",
        "减少无意义的折线与绕线",
        "主器件",
        "引脚最多",
        "电源输入回路器件",
        "电源输出回路器件",
        "反馈回路器件",
        "使能回路器件",
        "大致中间位置",
        "左侧引脚向左",
        "右侧引脚向右",
        "向上或向下折弯",
        "少折弯",
        "去耦电容",
        "竖直放置",
        "网络标签",
        "VIN/VOUT/GND",
        "隐藏所有网络名",
        "只显示器件值",
        "不显示器件名称/型号",
        "100kΩ",
        "0603WAF1003T5E",
        "没有值时该文字不显示",
        "一致长度",
        "旋转器件",
        "10 的整数倍",
        "布局布线",
        "sheetAt",
        "place",
        "frames",
        "wires",
        "flags",
        "ports",
        "notes",
        "wire.label",
        "web_search",
        "read_image",
        "lint.js",
        ".selfcheck/plan.json",
        "开卷",
    ):
        assert text in prompt
    assert "三区" not in prompt
    assert "超时" not in prompt and "1200" not in prompt
    for placeholder in (
        "{lint_rules}",
        "{pages_path}",
        "{lint_tool_path}",
    ):
        assert placeholder in n4.NODE4_USER_TEMPLATE
    assert "eprj3 评分标准" in n4.NODE4_USER_TEMPLATE
    assert "主器件" in n4.NODE4_USER_TEMPLATE
    assert "只显示器件值、不显示器件名称/型号" in n4.NODE4_USER_TEMPLATE
    assert "隐藏网络名" in n4.NODE4_USER_TEMPLATE
    # 提示词保持精简：系统提示词不超过 24 行。
    assert len(prompt.strip().splitlines()) <= 24


def test_open_book_lint_rules_are_loaded_and_injected() -> None:
    """开卷画图：节点 4 先加载 eprj3 的 L001–L011 评分标准再布局/走线。"""
    rules = n4._load_lint_rules_text()
    for code in ("L001", "L004", "L008", "L011"):
        assert code in rules
    assert "权重" in rules and "100 -" in rules
    prompt = n4.build_draw_prompt(
        design_path=Path("design.json"),
        datasheet_path=Path("datasheet.json"),
        requirement_path=Path("requirement.json"),
        geometry_path=Path("geometry_base.json"),
        design=design_2part(),
        geometry_base=geometry_base_for_place(),
        pages_path="/tmp/pages",
        lint_tool_path="lint.js",
    )
    assert "eprj3 评分标准" in prompt and "L008" in prompt and "L011" in prompt
    assert "/tmp/pages" in prompt
    assert "node lint.js .selfcheck/plan.json" in prompt


def test_draw_materializes_pages_and_lint_tool(tmp_path: Path) -> None:
    """绘图前把节点 2/3 的页面图与 lint.js 自检工具物化到节点 4 工作目录。"""
    state, design_path, out_dir = make_inputs(tmp_path)
    pages = design_path.parent / "pages"
    pages.mkdir(parents=True)
    (pages / "page-001.png").write_bytes(b"fake-png")
    runner = FakeRunner([DRAW_OK])

    result = n4.draw(
        state,
        runner=runner,
        geometry_fn=_fake_geometry,
        plan_fn=_fake_plan,
    )

    assert result["status"] == "ok", result.get("error")
    out_pages = out_dir / "pages" / "page-001.png"
    assert out_pages.is_file()
    lint_tool = out_dir / "lint.js"
    assert lint_tool.is_file()
    assert "__SKILL_DIR__" not in lint_tool.read_text(encoding="utf-8")
    prompt = runner.calls[0]
    assert str((out_dir / "pages").resolve()) in prompt
    assert "lint.js" in prompt
    assert "node lint.js .selfcheck/plan.json" in prompt
    assert "web_search" in prompt and "read_image" in prompt
    report = result["geometry_report"]
    assert report["pages_path"] == str((out_dir / "pages").resolve())
    assert report["lint_tool_path"] == str(lint_tool)


def test_run_agent_call_times_out() -> None:
    """单次 agent 调用超过硬超时必须抛 Node4Timeout。"""

    def slow_runner(*_args, **_kwargs) -> str:
        time.sleep(0.3)
        return "{}"

    with pytest.raises(n4.Node4Timeout):
        n4._run_agent_call(slow_runner, "", "", Path("."), 0.05)


def test_draw_aborts_on_agent_timeout(tmp_path: Path) -> None:
    """agent 超时：直接判定超时，不重试。"""
    state, _, _ = make_inputs(tmp_path)

    def slow_runner(*_args, **_kwargs) -> str:
        time.sleep(0.3)
        return "{}"

    result = n4.draw(
        state,
        runner=slow_runner,
        geometry_fn=lambda _design, _project: geometry_base_for_place(),
        agent_timeout=0.05,
    )
    assert result["status"] == "failed"
    assert "超时" in result["error"]
    assert result["geometry_report"]["timed_out"] is True
    assert result["geometry_report"]["agent_timeout_seconds"] == 0.05


# ---------------------------------------------------------------------------
# 图片自检（只在完整走线后一次截图 + 看图判违规）
# ---------------------------------------------------------------------------
def test_visual_checks_enabled_by_default_and_can_be_disabled(monkeypatch) -> None:
    monkeypatch.delenv(n4.NODE4_VISUAL_CHECK_ENV, raising=False)
    assert n4._visual_checks_enabled() is True
    monkeypatch.setenv(n4.NODE4_VISUAL_CHECK_ENV, "0")
    assert n4._visual_checks_enabled() is False
    monkeypatch.setenv(n4.NODE4_VISUAL_CHECK_ENV, "true")
    assert n4._visual_checks_enabled() is True


def test_vision_model_defaults_to_flash_and_can_be_overridden(monkeypatch) -> None:
    monkeypatch.delenv(n4.NODE4_VISION_MODEL_ENV, raising=False)
    monkeypatch.delenv("DSH_VISION_MODEL", raising=False)
    assert n4._vision_model() == "deepseek-flash"
    monkeypatch.setenv(n4.NODE4_VISION_MODEL_ENV, "vision-test")
    assert n4._vision_model() == "vision-test"


def test_visual_check_unreadable_is_not_a_pass() -> None:
    unreadable = ["model does not declare image input"]
    assert n4._visual_check_unreadable(unreadable) is True
    assert n4._visual_check_unreadable(["U1 引脚太密"]) is False


def test_parse_visual_check_pass_and_fail() -> None:
    verdict, errors, uncertain = n4._parse_visual_check(
        json.dumps({"verdict": "pass", "violations": [], "uncertain": ["U1 引脚太密"]})
    )
    assert verdict == "pass" and errors == [] and uncertain == ["U1 引脚太密"]

    verdict, errors, _ = n4._parse_visual_check(
        json.dumps(
            {
                "verdict": "fail",
                "violations": [
                    {"rule": "L004", "where": "U1", "detail": "导线穿符号体"},
                ],
            }
        )
    )
    assert verdict == "fail"
    assert any("L004" in error and "导线穿符号体" in error for error in errors)


def test_run_visual_check_prompts_read_image(tmp_path: Path) -> None:
    def runner(system_prompt: str, user_prompt: str, work_dir: Path) -> str:
        assert "视觉审查员" in system_prompt
        assert "read_image" in user_prompt
        return '{"verdict":"fail","violations":[{"rule":"L011","where":"R1","detail":"两端不等长"}]}'

    verdict, errors, _ = n4.run_visual_check(
        runner,
        tmp_path / "wiring.png",
        "L001 L011",
        tmp_path,
    )
    assert verdict == "fail"
    assert any("L011" in error for error in errors)


def test_run_visual_check_rejects_unreadable_image(tmp_path: Path) -> None:
    def runner(system_prompt: str, user_prompt: str, work_dir: Path) -> str:
        return json.dumps(
            {
                "verdict": "pass",
                "violations": [],
                "uncertain": ["model does not declare image input"],
            }
        )

    verdict, errors, uncertain = n4.run_visual_check(
        runner, tmp_path / "w.png", "", tmp_path
    )
    assert verdict == "unknown"
    assert errors == []
    assert any("自检无效" in item for item in uncertain)


def _fake_geometry(design_path: Path, _project: Path) -> dict:
    data = json.loads(Path(design_path).read_text(encoding="utf-8"))
    return geometry_for_wire() if "sch" in data else geometry_base_for_place()


def _fake_plan(_design_path: Path, _project: Path):
    return True, [], {"score": 100, "errors": 0, "warnings": 0}, ""


def test_draw_does_one_final_visual_check_and_does_not_block(
    tmp_path: Path, monkeypatch
) -> None:
    """只在完整走线后做一次图片自检；finding 只记录，不重试、不阻断。"""
    monkeypatch.setenv(n4.NODE4_VISUAL_CHECK_ENV, "1")
    state, _, _ = make_inputs(tmp_path)
    runner = FakeRunner([DRAW_OK])
    stages: list[str] = []

    def fake_render(stage, design, out, **kwargs):
        stages.append(stage)
        return out / f"{stage}.png"

    monkeypatch.setattr(n4, "render_stage_preview", fake_render)
    monkeypatch.setattr(
        n4,
        "run_visual_check",
        lambda *a, **k: ("fail", ["视觉审查 L004: 导线穿过 U1 符号体"], []),
    )

    result = n4.draw(
        state,
        runner=runner,
        vision_runner=lambda s, u, w: "",
        geometry_fn=_fake_geometry,
        plan_fn=_fake_plan,
    )

    assert result["status"] == "ok", result.get("error")
    assert len(runner.calls) == 1
    assert stages == ["wiring"]
    checks = result["geometry_report"]["visual_checks"]
    assert [item["stage"] for item in checks] == ["wiring"]
    assert checks[0]["verdict"] == "fail"


def test_draw_records_visual_check_error_without_blocking(
    tmp_path: Path, monkeypatch
) -> None:
    """图片自检不可用：只写报告，不让节点 4 失败。"""
    monkeypatch.setenv(n4.NODE4_VISUAL_CHECK_ENV, "1")
    state, _, _ = make_inputs(tmp_path)
    runner = FakeRunner([DRAW_OK])

    def broken_render(*_args, **_kwargs):
        raise RuntimeError("截图失败")

    monkeypatch.setattr(n4, "render_stage_preview", broken_render)

    result = n4.draw(
        state,
        runner=runner,
        vision_runner=lambda s, u, w: "",
        geometry_fn=_fake_geometry,
        plan_fn=_fake_plan,
    )

    assert result["status"] == "ok", result.get("error")
    assert len(runner.calls) == 1
    checks = result["geometry_report"]["visual_checks"]
    assert len(checks) == 1
    assert checks[0]["verdict"] == "error"
    assert "截图失败" in checks[0]["errors"][0]


# ---------------------------------------------------------------------------
# 输入硬门
# ---------------------------------------------------------------------------
def test_draw_rejects_multi_sheet_input(tmp_path: Path) -> None:
    design = design_2part()
    design["sheets"] = 2
    state, _, _ = make_inputs(tmp_path, design)
    result = n4.draw(state, runner=FakeRunner([]))
    assert result["status"] == "failed"
    assert "单页" in result["error"]


def test_draw_rejects_geometry_input(tmp_path: Path) -> None:
    design = design_2part()
    design["sch"] = {"place": {}}
    state, _, _ = make_inputs(tmp_path, design)
    result = n4.draw(state, runner=FakeRunner([]))
    assert result["status"] == "failed"
    assert "几何字段" in result["error"]


def test_draw_reports_missing_design(tmp_path: Path) -> None:
    result = n4.draw(
        {"lcsc": "C9999999", "design_path": str(tmp_path / "nope" / "design.json")},
        runner=FakeRunner([]),
    )
    assert result["status"] == "failed"
    assert "找不到" in result["error"]


# ---------------------------------------------------------------------------
# 完整流程（真实 build.js，离线）
# ---------------------------------------------------------------------------
@REAL_BUILD
def test_draw_success_with_real_build(tmp_path: Path) -> None:
    state, design_path, out_dir = make_inputs(tmp_path)
    source = json.loads(design_path.read_text(encoding="utf-8"))
    runner = FakeRunner([DRAW_OK])

    result = n4.draw(state, runner=runner)

    assert result["status"] == "ok", result.get("error")
    final = json.loads((out_dir / "design.json").read_text(encoding="utf-8"))
    assert final["parts"] == source["parts"]
    assert final["blocks"] == source["blocks"]
    assert "sch" in final
    assert "pcb" not in final and "board" not in final
    assert final["sch"]["place"] == DRAW_OK["place"]
    assert final["sch"]["frames"] == DRAW_OK["frames"]
    assert len(final["sch"]["wires"]) == 2
    assert (out_dir / "geometry_placed.json").is_file()
    assert (out_dir / "geometry_report.json").is_file()
    report = json.loads(
        (out_dir / "geometry_report.json").read_text(encoding="utf-8")
    )
    assert report["status"] == "ok"
    assert report["attempts"] == {"draw": 1}
    # lint 只记录、不参与节点 4 通过判定；阈值收敛在节点 5。
    assert report["lint"]["score"] >= 90
    # 单次调用同时拿到局部坐标与坐标换算规则，没有第二次走线调用
    assert len(runner.calls) == 1
    assert "pins[].at" in runner.calls[0]
    assert "sheetAt" in runner.calls[0]
    assert (out_dir / "placement_plan.json").is_file()
    assert (out_dir / "wiring_plan.json").is_file()


@REAL_BUILD
def test_draw_does_not_retry_bad_wire_plan(tmp_path: Path) -> None:
    """单次调用：走线不合格直接举手，不发起第二次调用。"""
    state, _, out_dir = make_inputs(tmp_path)
    bad = {
        **DRAW_OK,
        "wires": [
            {"net": "VIN", "points": [[180, 400], [180, 510], [280, 510]]},
            {"net": "GND", "points": [[220, 400], [220, 540], [320, 540]]},
        ],
    }
    runner = FakeRunner([bad])

    result = n4.draw(state, runner=runner)

    assert result["status"] == "needs_human"
    assert result["geometry_report"]["attempts"]["draw"] == 1
    assert len(runner.calls) == 1
    assert (out_dir / "design.incomplete.json").is_file()


@REAL_BUILD
def test_draw_does_not_retry_bad_place(tmp_path: Path) -> None:
    state, _, _ = make_inputs(tmp_path)
    bad = {**DRAW_OK, "place": {"C1": [200, 400, 0]}}
    runner = FakeRunner([bad])

    result = n4.draw(state, runner=runner)

    assert result["status"] == "needs_human"
    assert result["geometry_report"]["attempts"]["draw"] == 1
    assert len(runner.calls) == 1
    assert any("place 缺少器件：R1" in error for error in result["geometry_report"]["place_errors"])


@REAL_BUILD
def test_draw_requires_wires_in_single_output(tmp_path: Path) -> None:
    state, _, _ = make_inputs(tmp_path)
    layout_only = {
        "place": DRAW_OK["place"],
        "frames": DRAW_OK["frames"],
        "notes": DRAW_OK["notes"],
    }
    runner = FakeRunner([layout_only])

    result = n4.draw(state, runner=runner)

    assert result["status"] == "failed"
    assert result["geometry_report"]["attempts"]["draw"] == 1
    assert len(runner.calls) == 1
    assert "缺少 wires" in result["error"]


@REAL_BUILD
def test_draw_fails_once_when_output_is_not_json(tmp_path: Path) -> None:
    state, _, _ = make_inputs(tmp_path)
    runner = FakeRunner(["这不是 JSON"])

    result = n4.draw(state, runner=runner)

    assert result["status"] == "failed"
    assert result["geometry_report"]["attempts"]["draw"] == 1
    assert len(runner.calls) == 1


# ---------------------------------------------------------------------------
# profile / 默认模型
# ---------------------------------------------------------------------------
def test_node4_defaults_to_flash_and_high(monkeypatch, tmp_path: Path) -> None:
    for key in (
        "CHIPFLOW_MODEL",
        "DSH_MODEL",
        "CHIPFLOW_REASONING_EFFORT",
        "DSH_REASONING_EFFORT",
        "CHIPFLOW_MAX_TOKENS",
        "DSH_MAX_TOKENS",
        "CHIPFLOW_REQUEST_TIMEOUT",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setenv("CHIPFLOW_DSH_HOME", str(tmp_path))
    settings = n4._node4_settings("node4")
    assert settings.model == "deepseek-flash"
    assert settings.reasoning_effort == "high"
    assert settings.max_tokens >= n4.NODE4_MAX_TOKENS
    assert settings.request_timeout_seconds is None
    assert n4.NODE4_AGENT_TIMEOUT_SECONDS is None


def test_node4_profile_enables_web_image_and_lint_shell() -> None:
    root = Path(__file__).resolve().parents[1] / "dsh" / "profiles" / "node4"
    patch = (root / "cordis.patch.yml").read_text(encoding="utf-8")
    package = json.loads((root / "package.json").read_text(encoding="utf-8"))
    assert package["name"] == "dsh-profile-node4"
    for tool in ("persistent-bash", "terminal-bash"):
        assert f"- id: {tool}\n  disabled: true" in patch
    for tool in ("persistent-pwsh", "terminal-pwsh"):
        assert f"- id: {tool}\n  disabled: true" not in patch
    assert "read: true" in patch
    assert "readImage: true" in patch
    assert "write: false" in patch
    assert "edit: false" in patch
    assert "mode: workspace-write" in patch
    assert "workspaceRoot: !!js process.cwd()" in patch
    for plugin in (
        "@deepseek-ai/dsh-web",
        "@deepseek-ai/dsh-web-search-deepseek",
        "@deepseek-ai/dsh-web-deepseek-api",
        "@deepseek-ai/dsh-web-fetch-http",
        "@deepseek-ai/dsh-tool-web",
    ):
        assert plugin in patch


def test_node4_vision_profile_is_read_only_read_image_only() -> None:
    root = Path(__file__).resolve().parents[1] / "dsh" / "profiles" / "node4-vision"
    patch = (root / "cordis.patch.yml").read_text(encoding="utf-8")
    package = json.loads((root / "package.json").read_text(encoding="utf-8"))
    assert package["name"] == "dsh-profile-node4-vision"
    for tool in ("persistent-pwsh", "persistent-bash", "terminal-pwsh", "terminal-bash"):
        assert f"- id: {tool}\n  disabled: true" in patch
    assert "read: true" in patch
    assert "readImage: true" in patch
    assert "write: false" in patch
    assert "edit: false" in patch
    assert "mode: read-only" in patch
    assert "workspaceRoot: !!js process.cwd()" in patch
    for plugin in ("dsh-web", "dsh-tool-web"):
        assert plugin not in patch


def test_visual_runner_uses_dedicated_read_only_profile(monkeypatch) -> None:
    calls: list[str] = []

    class FakeSettings:
        model = ""
        reasoning_effort = ""
        request_timeout_seconds: float | None = 1.0

    def fake_settings(profile: str = "node4"):
        calls.append(profile)
        return FakeSettings()

    monkeypatch.setattr(n4, "_node4_settings", fake_settings)
    runner = n4._default_vision_runner()
    assert calls == ["node4-vision"]
    assert callable(runner)


@REAL_BUILD
def test_materialized_lint_tool_self_checks_candidate_plan(tmp_path: Path) -> None:
    """工作目录里的 lint.js 能合并候选 plan 并跑 build.js --plan 输出 lint 分数。"""
    state, design_path, out_dir = make_inputs(tmp_path)
    out_dir.mkdir(parents=True)
    shutil.copy2(design_path, out_dir / "design.json")
    tool = n4.materialize_lint_tool(out_dir)
    plan_dir = out_dir / ".selfcheck"
    plan_dir.mkdir(parents=True)
    (plan_dir / "plan.json").write_text(
        json.dumps(DRAW_OK, ensure_ascii=False), encoding="utf-8"
    )
    env = os.environ.copy()
    env["CHIPFLOW_EPRJ3_SKILL"] = str(n4.skill_dir())
    proc = subprocess.run(
        [shutil.which("node") or "node", str(tool), ".selfcheck/plan.json"],
        cwd=out_dir,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        env=env,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "lint score" in proc.stdout
    assert "[node4-lint] 自检完成" in proc.stdout


def test_materialized_lint_tool_handles_missing_plan(tmp_path: Path) -> None:
    state, design_path, out_dir = make_inputs(tmp_path)
    out_dir.mkdir(parents=True)
    shutil.copy2(design_path, out_dir / "design.json")
    tool = n4.materialize_lint_tool(out_dir)
    if shutil.which("node") is None:
        pytest.skip("需要 node")
    proc = subprocess.run(
        ["node", str(tool), ".selfcheck/missing.json"],
        cwd=out_dir,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert proc.returncode == 2
    assert "找不到候选 plan JSON" in proc.stderr


def test_materialized_lint_tool_reports_client_library_limitation(
    tmp_path: Path,
) -> None:
    if shutil.which("node") is None:
        pytest.skip("需要 node")
    design = design_2part()
    design["parts"][0]["ic"] = "CAP-SYSTEM"
    state, design_path, out_dir = make_inputs(tmp_path, design)
    out_dir.mkdir(parents=True)
    shutil.copy2(design_path, out_dir / "design.json")
    tool = n4.materialize_lint_tool(out_dir)
    plan_dir = out_dir / ".selfcheck"
    plan_dir.mkdir(parents=True)
    (plan_dir / "plan.json").write_text(
        json.dumps(DRAW_OK, ensure_ascii=False), encoding="utf-8"
    )
    proc = subprocess.run(
        ["node", str(tool), ".selfcheck/plan.json"],
        cwd=out_dir,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert proc.returncode == 0
    assert "系统库器件" in proc.stdout
    assert "L001–L011" in proc.stdout
