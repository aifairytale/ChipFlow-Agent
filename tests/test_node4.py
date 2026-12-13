"""节点 4 原理图几何绘制 / 计划校验 / 重试测试（离线，不调真实模型）。"""

from __future__ import annotations

import json
import shutil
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
        assert "布局与走线工程师" in system_prompt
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


def test_prompts_describe_three_zone_layout_and_long_wire_merge() -> None:
    """单次输出提示词写清三区、宽松布局、删标签、长线合并与开卷评分。"""
    prompt = n4.NODE4_SYSTEM_PROMPT
    for text in ("电源输入区", "电源输出区", "反馈回路区", "100–200", "长线", "label 必须为 false"):
        assert text in prompt
    assert "1170×825" in prompt
    assert "整体铺满" not in prompt and "铺满页面宽度" not in prompt
    assert "{lint_rules}" in n4.NODE4_USER_TEMPLATE
    # 不设时限；仍要求直接输出 JSON、不做长篇坐标推演。
    assert "超时" not in prompt and "1200" not in prompt
    assert "直接输出最终 JSON" in prompt
    assert "不要做长篇坐标推演" in prompt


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
    )
    assert "开卷评分标准" in prompt and "L008" in prompt and "L011" in prompt


def test_run_agent_call_times_out() -> None:
    """单次 agent 调用超过硬超时必须抛 Node4Timeout。"""

    def slow_runner(*_args, **_kwargs) -> str:
        time.sleep(0.3)
        return "{}"

    with pytest.raises(n4.Node4Timeout):
        n4._run_agent_call(slow_runner, "", "", Path("."), 0.05)


def test_draw_aborts_on_agent_timeout(tmp_path: Path) -> None:
    """agent 超时：直接判定超时，不进入重试。"""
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
# 视觉自检（布局后 / 走线后各一次截图 + 看图判违规）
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
    unreadable = ["model \"deepseek-v4-pro\" does not declare image input"]
    assert n4._visual_check_unreadable(unreadable) is True
    assert n4._visual_check_unreadable(["U1 引脚太密"]) is False


def test_build_layout_preview_adds_outward_stub_per_pin() -> None:
    placed = n4.merge_placement(design_2part(), PLACE_OK)
    preview = n4.build_layout_preview(placed, geometry_for_wire())
    wires = preview["sch"]["wires"]
    assert len(wires) == 4
    endpoints = {
        (tuple(wire["points"][0]), tuple(wire["points"][1]), wire["net"])
        for wire in wires
    }
    assert ((180, 400), (170, 400), "VIN") in endpoints
    assert ((220, 400), (230, 400), "GND") in endpoints
    assert ((280, 500), (270, 500), "VIN") in endpoints
    assert ((320, 500), (330, 500), "GND") in endpoints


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
        "wiring",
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
        runner, "wiring", tmp_path / "w.png", "", tmp_path
    )
    assert verdict == "unknown"
    assert errors == []
    assert any("自检无效" in item for item in uncertain)


def _fake_geometry(design_path: Path, _project: Path) -> dict:
    data = json.loads(Path(design_path).read_text(encoding="utf-8"))
    return geometry_for_wire() if "sch" in data else geometry_base_for_place()


def _fake_plan(_design_path: Path, _project: Path):
    return True, [], {"score": 100, "errors": 0, "warnings": 0}, ""


def test_draw_retries_when_layout_visual_check_fails(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv(n4.NODE4_VISUAL_CHECK_ENV, "1")
    state, _, out_dir = make_inputs(tmp_path)
    runner = FakeRunner([DRAW_OK, DRAW_OK])
    monkeypatch.setattr(
        n4, "render_stage_preview", lambda stage, design, out, **kw: out / f"{stage}.png"
    )
    replies = [
        ("fail", ["视觉审查 L008: C1 不在 10 mil 栅格"], []),
        ("pass", [], []),
        ("pass", [], []),
    ]
    checks: list[str] = []

    def fake_visual(*_args, **_kwargs):
        checks.append(_args[1])
        return replies.pop(0)

    monkeypatch.setattr(n4, "run_visual_check", fake_visual)

    result = n4.draw(
        state,
        runner=runner,
        vision_runner=lambda s, u, w: "",
        geometry_fn=_fake_geometry,
        plan_fn=_fake_plan,
    )

    assert result["status"] == "ok", result.get("error")
    assert len(runner.calls) == 2
    stages = [item["stage"] for item in result["geometry_report"]["visual_checks"]]
    assert stages == ["layout", "layout", "wiring"]


def test_draw_retries_when_wiring_visual_check_fails(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv(n4.NODE4_VISUAL_CHECK_ENV, "1")
    state, _, _ = make_inputs(tmp_path)
    runner = FakeRunner([DRAW_OK, DRAW_OK])
    monkeypatch.setattr(
        n4, "render_stage_preview", lambda stage, design, out, **kw: out / f"{stage}.png"
    )
    replies = [
        ("pass", [], []),
        ("fail", ["视觉审查 L004: 导线穿过 U1 符号体"], []),
        ("pass", [], []),
        ("pass", [], []),
    ]
    monkeypatch.setattr(n4, "run_visual_check", lambda *a, **k: replies.pop(0))

    result = n4.draw(
        state,
        runner=runner,
        vision_runner=lambda s, u, w: "",
        geometry_fn=_fake_geometry,
        plan_fn=_fake_plan,
    )

    assert result["status"] == "ok", result.get("error")
    assert len(runner.calls) == 2
    stages = [item["stage"] for item in result["geometry_report"]["visual_checks"]]
    assert stages == ["layout", "wiring", "layout", "wiring"]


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
def test_draw_retries_wire_with_error_feedback(tmp_path: Path) -> None:
    state, _, out_dir = make_inputs(tmp_path)
    bad = {
        **DRAW_OK,
        "wires": [
            {"net": "VIN", "points": [[180, 400], [180, 510], [280, 510]]},
            {"net": "GND", "points": [[220, 400], [220, 540], [320, 540]]},
        ],
    }
    runner = FakeRunner([bad, DRAW_OK])

    result = n4.draw(state, runner=runner)

    assert result["status"] == "ok", result.get("error")
    assert result["geometry_report"]["attempts"]["draw"] == 2
    assert len(runner.calls) == 2
    assert "上一次输出没有通过校验" in runner.calls[1]
    # 重试时布局已固定，并附上真实 sheetAt 表
    assert "place/frames 已固定" in runner.calls[1]
    assert "[180, 400]" in runner.calls[1]
    assert (out_dir / "design.json").is_file()


@REAL_BUILD
def test_draw_retries_place_with_error_feedback(tmp_path: Path) -> None:
    state, _, _ = make_inputs(tmp_path)
    bad = {**DRAW_OK, "place": {"C1": [200, 400, 0]}}
    runner = FakeRunner([bad, DRAW_OK])

    result = n4.draw(state, runner=runner)

    assert result["status"] == "ok", result.get("error")
    assert result["geometry_report"]["attempts"]["draw"] == 2
    assert len(runner.calls) == 2
    assert "place 缺少器件：R1" in runner.calls[1]


@REAL_BUILD
def test_draw_gives_up_after_three_bad_plans(tmp_path: Path) -> None:
    state, _, out_dir = make_inputs(tmp_path)
    bad = {
        **DRAW_OK,
        "wires": [
            {"net": "VIN", "points": [[180, 400], [180, 510], [280, 510]]},
            {"net": "GND", "points": [[220, 400], [220, 540], [320, 540]]},
        ],
    }
    runner = FakeRunner([bad, bad, bad])

    result = n4.draw(state, runner=runner)

    assert result["status"] == "needs_human"
    assert result["geometry_report"]["attempts"]["draw"] == 3
    assert (out_dir / "design.incomplete.json").is_file()


@REAL_BUILD
def test_draw_requires_wires_in_same_output(tmp_path: Path) -> None:
    state, _, _ = make_inputs(tmp_path)
    layout_only = {
        "place": DRAW_OK["place"],
        "frames": DRAW_OK["frames"],
        "notes": DRAW_OK["notes"],
    }
    runner = FakeRunner([layout_only, DRAW_OK])

    result = n4.draw(state, runner=runner)

    assert result["status"] == "ok", result.get("error")
    assert result["geometry_report"]["attempts"]["draw"] == 2
    assert "缺少 wires" in runner.calls[1]


@REAL_BUILD
def test_draw_marks_failed_when_output_is_not_json(tmp_path: Path) -> None:
    state, _, _ = make_inputs(tmp_path)
    runner = FakeRunner(["这不是 JSON", "还是不是", "仍然不是"])

    result = n4.draw(state, runner=runner)

    assert result["status"] == "failed"
    assert result["geometry_report"]["attempts"]["draw"] == 3


# ---------------------------------------------------------------------------
# profile / 默认模型
# ---------------------------------------------------------------------------
def test_node4_defaults_to_pro_and_max(monkeypatch, tmp_path: Path) -> None:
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
    assert settings.model == "deepseek-v4-pro"
    assert settings.reasoning_effort == "high"
    assert settings.max_tokens >= n4.NODE4_MAX_TOKENS
    assert settings.request_timeout_seconds is None
    assert n4.NODE4_AGENT_TIMEOUT_SECONDS is None


def test_node4_profile_is_read_only_and_can_read_images() -> None:
    root = Path(__file__).resolve().parents[1] / "dsh" / "profiles" / "node4"
    patch = (root / "cordis.patch.yml").read_text(encoding="utf-8")
    package = json.loads((root / "package.json").read_text(encoding="utf-8"))
    assert package["name"] == "dsh-profile-node4"
    for tool in ("persistent-pwsh", "persistent-bash", "terminal-pwsh", "terminal-bash"):
        assert f"- id: {tool}\n  disabled: true" in patch
    assert "read: true" in patch
    assert "readImage: true" in patch
    assert "write: false" in patch
    assert "edit: false" in patch
    assert "mode: read-only" in patch
    assert "workspaceRoot: !!js process.cwd()" in patch
