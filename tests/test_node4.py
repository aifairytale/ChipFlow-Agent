"""节点 4 原理图几何绘制 / 计划校验 / 单次调用测试（离线，不调真实模型）。"""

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
        assert "工程师" in system_prompt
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


def test_prompts_keep_stepwise_mainline_layout_and_output_contract() -> None:
    """系统提示词：5 步主线布局 + 分组走线/等长规则 + 开卷门禁 + 联网/读图 + 完整输出契约。"""
    prompt = n4.NODE4_SYSTEM_PROMPT
    for text in (
        "资深的电路原理图布局布线工程师",
        "L001–L011",
        "走线大方美观",
        "减少无意义的折线与绕线",
        "允许参考或学习其中的人类绘图方式",
        "主器件",
        "引脚最多",
        "电源输入回路器件",
        "电源输出回路器件",
        "反馈回路器件",
        "使能回路器件",
        "等其他引脚上的器件",
        "第一步: 放置主IC",
        "第二步: 找到主IC的电源输入管脚（一般为VIN）",
        "向外(远离器件中心的一端)拉出直线(走线禁止折弯)",
        "向上走线3个单位随后放置VIN网络标识",
        "VIN网络标识是输入主线的最远端",
        "第三步: 在输入主线上布置电源输入回路器件",
        "垂直等间距对齐",
        "一端共用主线，另一端公用GND网络标识",
        "第三步: 找到主IC的电源输出管脚（一般为SW）",
        "向上走线3个单位随后放置VOUT网络标识",
        "VOUT网络标识是输出主线的最远端",
        "第四步: 在输出主线上布置电源输出回路器件",
        "电感横向放置在主线上",
        "续流二极管竖向放置在电感靠近IC管脚的一侧",
        "第五步：完成剩余引脚的布局布线",
        "大致中间位置",
        "只有一个 block 一个 frame",
        "每一个引脚上的器件算作一组",
        "（引脚在左侧向左、在右侧向右）",
        "向上或向下折弯",
        "直至不遮挡的空白区域再开始布局布线该引脚器件",
        "去耦电容",
        "竖直放置",
        "网络标签",
        "VIN/VOUT/GND",
        "隐藏所有网络名",
        "电源 flag 名称不隐藏",
        "器件一端连接IC引脚则不计算等长默认其等长",
        "组内折弯的线段不能用于计算等长，等长计算使用连续线段，禁止Agent使用折弯线段作弊",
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
        "开卷",
        "build.js",
        "节点 5",
    ):
        assert text in prompt
    assert "三区" not in prompt
    assert "超时" not in prompt and "1200" not in prompt
    assert "lint.js" not in prompt
    assert ".selfcheck/plan.json" not in prompt
    assert "少折弯" not in prompt
    for placeholder in (
        "{lint_rules}",
        "{pages_path}",
    ):
        assert placeholder in n4.NODE4_USER_TEMPLATE
    assert "{lint_tool_path}" not in n4.NODE4_USER_TEMPLATE
    assert "eprj3 评分标准" in n4.NODE4_USER_TEMPLATE
    assert "主器件" in n4.NODE4_USER_TEMPLATE
    assert "只显示器件值、不显示器件名称/型号" in n4.NODE4_USER_TEMPLATE
    assert "隐藏网络名" in n4.NODE4_USER_TEMPLATE
    assert "不跑 build.js" in n4.NODE4_USER_TEMPLATE
    assert "唯一一次视觉自检" in n4.NODE4_USER_TEMPLATE
    # 系统提示词按用户给定全文逐字落地：39 行，首尾保持原文。
    lines = prompt.strip().splitlines()
    assert len(lines) == 39
    assert lines[0] == "你是一位资深的电路原理图布局布线工程师。"
    assert lines[-1] == "每个电源网络至少一个 flag（kind 与 powers 一致）；wire.label 一律 false，电源 flag 名称不隐藏;"


def test_system_prompt_matches_doc() -> None:
    """文档 3.1 节的 NODE4_SYSTEM_PROMPT 必须与代码中的全文一致。"""
    doc = (Path(__file__).resolve().parents[1] / "docs" / "node4-schematic-geometry.md").read_text(
        encoding="utf-8"
    )
    marker = "### 3.1 系统提示词（`NODE4_SYSTEM_PROMPT`，绘图）\n\n```text\n"
    start = doc.index(marker) + len(marker)
    end = doc.index("\n```\n", start)
    assert doc[start:end] == n4.NODE4_SYSTEM_PROMPT.strip()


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
    )
    assert "eprj3 评分标准" in prompt and "L008" in prompt and "L011" in prompt
    assert "/tmp/pages" in prompt
    assert "node lint.js .selfcheck/plan.json" not in prompt
    assert "不跑 build.js" in prompt


def test_draw_materializes_pages_without_lint_tool(tmp_path: Path) -> None:
    """绘图前只物化手册页面图；节点 4 不再生成 lint.js 自检工具。"""
    state, design_path, out_dir = make_inputs(tmp_path)
    pages = design_path.parent / "pages"
    pages.mkdir(parents=True)
    (pages / "page-001.png").write_bytes(b"fake-png")
    runner = FakeRunner([DRAW_OK])

    result = n4.draw(
        state,
        runner=runner,
        geometry_fn=_fake_geometry,
    )

    assert result["status"] == "ok", result.get("error")
    out_pages = out_dir / "pages" / "page-001.png"
    assert out_pages.is_file()
    assert not (out_dir / "lint.js").exists()
    prompt = runner.calls[0]
    assert str((out_dir / "pages").resolve()) in prompt
    assert "lint.js" not in prompt
    assert "node lint.js .selfcheck/plan.json" not in prompt
    assert "web_search" in prompt and "read_image" in prompt
    report = result["geometry_report"]
    assert report["pages_path"] == str((out_dir / "pages").resolve())
    assert "lint_tool_path" not in report
    assert "visual_checks" not in report
    assert "lint" not in report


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
# 视觉模型 / 几何换算 / 节点5后的唯一一次视觉自检与局部修补
# ---------------------------------------------------------------------------
def test_vision_model_defaults_to_flash_and_can_be_overridden(monkeypatch) -> None:
    monkeypatch.delenv(n4.NODE4_VISION_MODEL_ENV, raising=False)
    monkeypatch.delenv("DSH_VISION_MODEL", raising=False)
    assert n4._vision_model() == "deepseek-flash"
    monkeypatch.setenv(n4.NODE4_VISION_MODEL_ENV, "vision-test")
    assert n4._vision_model() == "vision-test"


def test_geometry_with_placement_matches_build_geometry() -> None:
    """放置后 sheetAt 由纯 Python 换算，与 build.js --geometry 同口径。"""
    placed = n4._geometry_with_placement(
        geometry_base_for_place(), PLACE_OK["place"]
    )
    expected = geometry_for_wire()
    assert placed["parts"] == expected["parts"]


def test_parse_repair_response_accepts_patch_and_defaults() -> None:
    parsed = n4.parse_repair_response(
        json.dumps(
            {
                "verdict": "fail",
                "violations": [
                    {"rule": "L001", "where": "R1", "detail": "与 C1 重叠"}
                ],
                "patch": {"frames": {"1": [100, 290, 400, 610]}},
                "changes": ["扩大 frame"],
            },
            ensure_ascii=False,
        )
    )
    assert parsed["verdict"] == "fail"
    assert parsed["violations"][0]["rule"] == "L001"
    assert parsed["patch"]["frames"]["1"] == [100, 290, 400, 610]
    assert parsed["changes"] == ["扩大 frame"]

    passed = n4.parse_repair_response('{"verdict":"pass"}')
    assert passed["verdict"] == "pass" and passed["patch"] == {}


def test_apply_local_patch_only_changes_named_items() -> None:
    design = n4.merge_wiring(n4.merge_placement(design_2part(), PLACE_OK), WIRE_OK)
    patched, errors = n4.apply_local_patch(
        design,
        {
            "place": {"C1": [210, 400, 0]},
            "wires": {
                "replace": [
                    {
                        "index": 0,
                        "value": {
                            "net": "VIN",
                            "points": [[190, 400], [190, 500], [280, 500]],
                            "label": True,
                        },
                    }
                ]
            },
        },
    )
    assert errors == []
    assert patched["sch"]["place"]["C1"] == [210, 400, 0]
    assert patched["sch"]["place"]["R1"] == design["sch"]["place"]["R1"]
    assert patched["sch"]["wires"][0]["points"][0] == [190, 400]
    assert patched["sch"]["wires"][0]["label"] is False
    assert patched["sch"]["wires"][1] == design["sch"]["wires"][1]
    assert design["sch"]["place"]["C1"] == [200, 400, 0]


def test_apply_local_patch_rejects_bad_ops() -> None:
    design = n4.merge_wiring(n4.merge_placement(design_2part(), PLACE_OK), WIRE_OK)
    _patched, errors = n4.apply_local_patch(
        design,
        {
            "frames": {"9": [0, 0, 100, 100]},
            "wires": {"remove": [99], "replace": [{"index": 0, "value": {}}]},
        },
    )
    assert any("不是现有 block 框编号" in error for error in errors)
    assert any("越界" in error for error in errors)


def _fake_geometry(design_path: Path, _project: Path) -> dict:
    data = json.loads(Path(design_path).read_text(encoding="utf-8"))
    return geometry_for_wire() if "sch" in data else geometry_base_for_place()


def _seed_review(tmp_path: Path):
    """节点4 已画完的 design.json + 节点5 的构建报告与截图。"""
    state, design_path, out_dir = make_inputs(tmp_path)
    full = n4.merge_wiring(n4.merge_placement(design_2part(), PLACE_OK), WIRE_OK)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "design.json").write_text(
        json.dumps(full, ensure_ascii=False), encoding="utf-8"
    )
    (out_dir / "geometry_base.json").write_text(
        json.dumps(geometry_base_for_place(), ensure_ascii=False), encoding="utf-8"
    )
    node5_dir = tmp_path / "work" / "node5" / LCSC
    attempt_dir = node5_dir / "attempt_1"
    shot_dir = attempt_dir / "screenshots"
    shot_dir.mkdir(parents=True)
    png = shot_dir / "P1.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n")
    report = {
        "lcsc": LCSC,
        "attempt": 1,
        "status": "redraw",
        "score": 70,
        "threshold": 100,
        "findings": [
            {
                "gate": "lint",
                "code": "L001",
                "level": "error",
                "message": "symbols overlap",
                "fix": "move R1",
            }
        ],
        "redraw_suggestions": ["[lint L001] move R1"],
        "design_path": str(out_dir / "design.json"),
        "project_dir": str(attempt_dir),
        "screenshots": [str(png)],
    }
    report_path = node5_dir / "build_attempt_1.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    review_state = {
        "lcsc": LCSC,
        "design_path": str(out_dir / "design.json"),
        "out_dir": str(out_dir),
        "build_root": str(tmp_path / "work" / "node5"),
    }
    return review_state, out_dir, png


def test_review_and_patch_reads_node5_screenshot_and_patches_locally(
    tmp_path: Path,
) -> None:
    """节点 5 截图 + 不合格项 → 节点 4 唯一一次视觉自检 → 只局部改 frame。"""
    review_state, out_dir, _png = _seed_review(tmp_path)
    runner = FakeRunner(
        [
            {
                "verdict": "fail",
                "violations": [
                    {"rule": "L001", "where": "R1", "detail": "与 C1 重叠"}
                ],
                "uncertain": [],
                "patch": {"frames": {"1": [100, 290, 400, 610]}},
                "changes": ["frame 下沿外扩 10"],
            }
        ]
    )

    result = n4.review_and_patch(review_state, runner=runner)

    assert result["status"] == "ok", result.get("error")
    assert len(runner.calls) == 1
    prompt = runner.calls[0]
    assert "review/attempt_1/P1.png" in prompt
    assert "read_image" in prompt
    assert "symbols overlap" in prompt and "move R1" in prompt
    assert "局部修改" in prompt and "不重新绘制" in prompt
    assert "禁止重画" in n4.VISUAL_REPAIR_SYSTEM_PROMPT
    assert "只做局部修改" in n4.VISUAL_REPAIR_SYSTEM_PROMPT

    final = json.loads((out_dir / "design.json").read_text(encoding="utf-8"))
    assert final["sch"]["frames"]["1"] == [100, 290, 400, 610]
    assert final["sch"]["place"] == DRAW_OK["place"]
    assert [
        {**wire, "label": False} for wire in DRAW_OK["wires"]
    ] == final["sch"]["wires"]
    repair = result["repair_report"]
    assert repair["verdict"] == "fail" and repair["changed"] is True
    assert repair["screenshots"]
    assert (out_dir / "repair_report.json").is_file()
    assert (out_dir / "design.before_repair_1.json").is_file()
    geometry_report = json.loads(
        (out_dir / "geometry_report.json").read_text(encoding="utf-8")
    )
    assert geometry_report["repairs"][0]["changed"] is True

    # 每次绘图只允许唯一一次视觉自检：即使换成节点5第2次报告也直接交人、不再调用模型
    node5_dir = Path(review_state["build_root"]) / LCSC
    (node5_dir / "build_attempt_2.json").write_text(
        json.dumps({"lcsc": LCSC, "attempt": 2, "status": "ok"}, ensure_ascii=False),
        encoding="utf-8",
    )
    again = n4.review_and_patch(review_state, runner=runner)
    assert again["status"] == "needs_human"
    assert "唯一一次视觉自检" in again["error"]
    assert len(runner.calls) == 1


def test_review_resolves_custom_out_dir_design(tmp_path: Path) -> None:
    """--review 配合 --out-dir 时，默认读取该输出目录里的 design.json。"""
    review_state, out_dir, _png = _seed_review(tmp_path)
    custom = {
        "lcsc": LCSC,
        "out_dir": str(out_dir),
        "build_root": review_state["build_root"],
    }
    runner = FakeRunner(
        [{"verdict": "pass", "violations": [], "patch": {}, "changes": []}]
    )
    result = n4.review_and_patch(custom, runner=runner)
    assert result["status"] == "ok", result.get("error")
    assert result["repair_report"]["design_path"] == str(out_dir / "design.json")


def test_review_and_patch_pass_keeps_design_unchanged(tmp_path: Path) -> None:
    review_state, out_dir, _png = _seed_review(tmp_path)
    before = (out_dir / "design.json").read_text(encoding="utf-8")
    runner = FakeRunner(
        [{"verdict": "pass", "violations": [], "patch": {}, "changes": []}]
    )

    result = n4.review_and_patch(review_state, runner=runner)

    assert result["status"] == "ok"
    assert result["repair_report"]["changed"] is False
    assert (out_dir / "design.json").read_text(encoding="utf-8") == before


def test_review_and_patch_invalid_geometry_keeps_original_design(
    tmp_path: Path,
) -> None:
    review_state, out_dir, _png = _seed_review(tmp_path)
    before = (out_dir / "design.json").read_text(encoding="utf-8")
    runner = FakeRunner(
        [
            {
                "verdict": "fail",
                "violations": [{"rule": "L002", "where": "R1", "detail": "超出 frame"}],
                "patch": {"frames": {"1": [100, 300, 250, 600]}},
            }
        ]
    )

    result = n4.review_and_patch(review_state, runner=runner)

    assert result["status"] == "needs_human"
    assert result["repair_report"]["validation_errors"]
    assert (out_dir / "design.json").read_text(encoding="utf-8") == before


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
    # 节点 4 不再跑 build.js --plan / lint 自检，报告里没有 lint 与视觉自检字段
    assert "lint" not in report
    assert "visual_checks" not in report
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


# ---------------------------------------------------------------------------
# Codex Agent（简短提示词 + 直接编辑 design.json）
# ---------------------------------------------------------------------------
class FakeCodexRunner:
    """模拟 Codex：在 work_dir/design.json 里直接写入 sch，返回最终文本。"""

    def __init__(self, mutator=None, reply: str = "已完成原理图布局布线。") -> None:
        self.mutator = mutator
        self.reply = reply
        self.calls: list[tuple[str, str]] = []

    @staticmethod
    def _default_edit(design_path: Path) -> None:
        data = json.loads(design_path.read_text(encoding="utf-8"))
        data["sch"] = {
            "place": DRAW_OK["place"],
            "frames": DRAW_OK["frames"],
            "wires": [
                {**wire, "label": True} for wire in DRAW_OK["wires"]
            ],
            "flags": DRAW_OK["flags"],
            "ports": DRAW_OK["ports"],
            "notes": DRAW_OK["notes"],
        }
        design_path.write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8"
        )

    def __call__(self, system_prompt: str, user_prompt: str, work_dir: Path) -> str:
        self.calls.append((system_prompt, user_prompt))
        design_path = Path(work_dir) / "design.json"
        if self.mutator is not None:
            self.mutator(design_path)
        else:
            self._default_edit(design_path)
        return self.reply


def test_codex_prompt_is_short_and_explains_design_json_edit() -> None:
    prompt = n4.build_codex_draw_prompt(
        design_path=Path("work/node4/C15051/design.json"),
        datasheet_path=Path("work/node4/C15051/datasheet.json"),
        requirement_path=Path("work/node4/C15051/requirement.json"),
        geometry_path=Path("work/node4/C15051/geometry_base.json"),
        pages_path=Path("work/node4/C15051/pages"),
    )
    assert len(n4.CODEX_SYSTEM_PROMPT) < 400
    assert len(prompt) < 1600
    assert "design.json" in n4.CODEX_SYSTEM_PROMPT
    assert "sch" in n4.CODEX_SYSTEM_PROMPT
    for needle in (
        "design.json",
        "geometry_base.json",
        '"sch"',
        "pins[].at",
        "sheetAt",
        "10",
        "wire.label",
        "place",
        "frames",
        "wires",
        "flags",
        "powers",
        "pcb/board",
    ):
        assert needle in prompt
    # Codex 用简短提示词，不注入 DSH 的分步算法/评分表/工具清单。
    for dsh_only in ("eprj3 评分标准", "第一步", "web_search", "read_image", "L001"):
        assert dsh_only not in prompt
        assert dsh_only not in n4.CODEX_SYSTEM_PROMPT


def test_codex_prompt_matches_doc() -> None:
    doc = (
        Path(__file__).resolve().parents[1] / "docs" / "node4-schematic-geometry.md"
    ).read_text(encoding="utf-8")
    marker = (
        "### 3.4 Codex Agent 绘图提示词（`CODEX_SYSTEM_PROMPT` / "
        "`CODEX_USER_TEMPLATE`）\n"
    )
    section = doc[doc.index(marker) + len(marker) :]
    blocks = []
    cursor = 0
    while len(blocks) < 2:
        start = section.index("```text\n", cursor) + len("```text\n")
        end = section.index("\n```\n", start)
        blocks.append(section[start:end])
        cursor = end + 1
    assert blocks[0] == n4.CODEX_SYSTEM_PROMPT.strip()
    assert blocks[1] == n4.CODEX_USER_TEMPLATE.strip()


def test_draw_codex_reads_design_json_and_normalizes_geometry(tmp_path: Path) -> None:
    state, _, out_dir = make_inputs(tmp_path)
    runner = FakeCodexRunner()

    result = n4.draw(
        state,
        runner=runner,
        agent="codex",
        geometry_fn=_fake_geometry,
    )

    assert result["status"] == "ok", result.get("error")
    assert len(runner.calls) == 1
    system_prompt, user_prompt = runner.calls[0]
    assert system_prompt.strip() == n4.CODEX_SYSTEM_PROMPT.strip()
    assert "eprj3 评分标准" not in user_prompt
    assert "工作目录" in user_prompt

    final = json.loads((out_dir / "design.json").read_text(encoding="utf-8"))
    assert final["parts"] == design_2part()["parts"]
    assert final["blocks"] == design_2part()["blocks"]
    assert final["sch"]["place"] == DRAW_OK["place"]
    assert final["sch"]["frames"] == DRAW_OK["frames"]
    assert all(wire["label"] is False for wire in final["sch"]["wires"])
    assert final["sch"]["flags"] == DRAW_OK["flags"]
    assert "pcb" not in final and "board" not in final
    assert (out_dir / "design.codex.json").is_file()
    assert (out_dir / "placement_plan.json").is_file()
    assert (out_dir / "wiring_plan.json").is_file()
    report = result["geometry_report"]
    assert report["agent_backend"] == "codex"
    assert report["attempts"] == {"draw": 1}
    assert report["status"] == "ok"


def test_draw_codex_rejects_circuit_changes_and_restores_design(
    tmp_path: Path,
) -> None:
    state, _, out_dir = make_inputs(tmp_path)

    def mutate(design_path: Path) -> None:
        data = json.loads(design_path.read_text(encoding="utf-8"))
        data["parts"][0]["value"] = "99uF"
        data["sch"] = {**DRAW_OK}
        design_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    runner = FakeCodexRunner(mutate)
    result = n4.draw(
        state, runner=runner, agent="codex", geometry_fn=_fake_geometry
    )

    assert result["status"] == "failed"
    assert "修改了电路定义" in result["error"]
    assert len(runner.calls) == 1
    restored = json.loads((out_dir / "design.json").read_text(encoding="utf-8"))
    assert restored == design_2part()
    assert (out_dir / "design.codex.json").is_file()


def test_draw_codex_rejects_pcb_board_and_missing_sch(tmp_path: Path) -> None:
    state, _, out_dir = make_inputs(tmp_path)

    def add_pcb(design_path: Path) -> None:
        data = json.loads(design_path.read_text(encoding="utf-8"))
        data["sch"] = {**DRAW_OK}
        data["pcb"] = {}
        design_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    result = n4.draw(
        state,
        runner=FakeCodexRunner(add_pcb),
        agent="codex",
        geometry_fn=_fake_geometry,
    )
    assert result["status"] == "failed"
    assert "禁止字段" in result["error"]
    assert (out_dir / "design.json").read_text(encoding="utf-8").find("sch") == -1

    no_edit = FakeCodexRunner(lambda _path: None)
    result = n4.draw(
        state, runner=no_edit, agent="codex", geometry_fn=_fake_geometry
    )
    assert result["status"] == "failed"
    assert "缺少 sch" in result["error"]


def test_draw_codex_restores_design_on_geometry_failure(tmp_path: Path) -> None:
    state, _, out_dir = make_inputs(tmp_path)

    def bad_wire(design_path: Path) -> None:
        data = json.loads(design_path.read_text(encoding="utf-8"))
        data["sch"] = {
            **DRAW_OK,
            "wires": [
                {
                    "net": "VIN",
                    "points": [[180, 400], [180, 510], [280, 510]],
                    "label": False,
                },
                {
                    "net": "GND",
                    "points": [[220, 400], [220, 540], [320, 540]],
                    "label": False,
                },
            ],
        }
        design_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    runner = FakeCodexRunner(bad_wire)
    result = n4.draw(
        state, runner=runner, agent="codex", geometry_fn=_fake_geometry
    )

    assert result["status"] == "needs_human"
    assert len(runner.calls) == 1
    restored = json.loads((out_dir / "design.json").read_text(encoding="utf-8"))
    assert restored == design_2part()
    raw = json.loads((out_dir / "design.codex.json").read_text(encoding="utf-8"))
    assert "sch" in raw


def test_draw_rejects_unknown_agent(tmp_path: Path) -> None:
    state, _, _ = make_inputs(tmp_path)
    runner = FakeRunner([])
    result = n4.draw(state, runner=runner, agent="bogus")
    assert result["status"] == "failed"
    assert "未知 agent" in result["error"]
    assert runner.calls == []


def test_default_runner_codex_uses_codex_module(monkeypatch, tmp_path: Path) -> None:
    from chipflow.agent import codex

    codex_settings = codex.CodexSettings(model="gpt-test", reasoning_effort="medium")
    calls: list[dict] = []

    monkeypatch.setattr(codex, "load_settings", lambda: codex_settings)

    def fake_run(
        system_prompt: str,
        user_prompt: str,
        work_dir: Path,
        *,
        settings=None,
        result_path=None,
    ) -> str:
        calls.append(
            {
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
                "work_dir": work_dir,
                "settings": settings,
                "result_path": result_path,
            }
        )
        return "ok"

    monkeypatch.setattr(codex, "run_agent_turn", fake_run)
    runner = n4._default_runner("codex")
    assert runner("sys", "user", tmp_path) == "ok"
    assert calls[0]["settings"] is codex_settings
    assert Path(calls[0]["result_path"]) == tmp_path / "codex_turn.json"


def test_cli_dump_prompt_codex(monkeypatch, capsys, tmp_path: Path) -> None:
    state, _, out_dir = make_inputs(tmp_path)
    monkeypatch.setattr(
        n4,
        "run_geometry",
        lambda _design_path, _project: geometry_base_for_place(),
    )
    rc = n4.main(
        [
            "--lcsc",
            LCSC,
            "--design",
            state["design_path"],
            "--out-dir",
            str(out_dir),
            "--agent",
            "codex",
            "--dump-prompt",
        ]
    )
    out = capsys.readouterr()
    assert rc == 0
    assert "CODEX SYSTEM PROMPT" in out.out
    assert "CODEX USER PROMPT" in out.out
    assert "NODE4 SYSTEM PROMPT" not in out.out
    assert "pins[].at" in out.out
