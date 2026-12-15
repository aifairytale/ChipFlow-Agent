"""节点 3 recipe 选型 / 计划校验 / 组装 / 重试测试（离线，不调模型）。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from chipflow.workflow import component_catalog
from chipflow.workflow import node3_recipe as n3
from chipflow.workflow.recipe_prepare import build_catalog, skill_dir

LCSC = "C42376977"
NODE_AVAILABLE = shutil.which("node") is not None


def spec_8pin() -> dict:
    return {
        "part": {
            "lcsc": LCSC,
            "mfr_pn": "XXL1509-5.0",
            "manufacturer": "XBLW",
            "topology": "buck",
            "description": "4.5-40V 输入，5V/3A 固定输出，SOIC-8",
        },
        "vout": {"settable": False, "fixed": 5.0, "vref": None, "formula": None},
        "vin": {"min": 4.5, "max": 40},
        "iout": {"max": 3.0},
        "pins": [
            {"num": "1", "name": "VIN", "type": "power", "function": "输入"},
            {"num": "2", "name": "SW", "type": "output", "function": "开关"},
            {"num": "3", "name": "FB", "type": "input", "function": "反馈"},
            {"num": "4", "name": "EN", "type": "input", "function": "使能"},
            {"num": "5", "name": "GND", "type": "ground", "function": "地"},
            {"num": "6", "name": "GND", "type": "ground", "function": "地"},
            {"num": "7", "name": "GND", "type": "ground", "function": "地"},
            {"num": "8", "name": "GND", "type": "ground", "function": "地"},
        ],
        "app_circuit": {
            "components": [
                {"ref": "L1", "kind": "inductor", "value": "10uH", "connects": ["SW", "5V"]}
            ],
            "description": "典型降压应用",
            "notes": [],
        },
        "tunable": [],
        "missing": [],
        "conflicts": [],
    }


def spec_6pin() -> dict:
    spec = spec_8pin()
    spec["part"]["description"] = "SOT23-6 降压"
    spec["pins"] = spec["pins"][:6]
    return spec


def catalog_stub() -> dict:
    return {
        "recipe_count": 2,
        "recipes": [
            {
                "name": "buck-5v",
                "parts": ["C1", "U1", "L1", "R1", "R2", "C2"],
                "nets": ["5V", "FB", "GND", "SW_PHASE", "VIN"],
                "params": {},
                "blocks": ["BUCK CONVERTER"],
            },
            {
                "name": "ldo-3v3",
                "parts": ["U1", "C1", "C2"],
                "nets": ["3V3", "GND", "5V"],
                "params": {},
                "blocks": ["LDO"],
            },
        ],
    }


def _net_for_pin(name: str) -> str:
    return {
        "VIN": "VIN",
        "SW": "SW_PHASE",
        "FB": "FB",
        "EN": "VIN",
        "GND": "GND",
    }.get(name.upper(), "NC")


def plan_recipe(spec: dict | None = None, **overrides) -> dict:
    spec = spec or spec_8pin()
    plan = {
        "strategy": "recipe",
        "topology": "buck",
        "base_recipes": [
            {"name": "buck-5v", "reason": "唯一 buck 骨架", "params": {}, "net_renames": {}}
        ],
        "ic_binding": {
            "ref": "U1",
            "lcsc": LCSC,
            "device": "XXL1509-5.0",
            "pins": {
                pin["num"]: _net_for_pin(str(pin.get("name") or ""))
                for pin in spec["pins"]
            },
        },
        "parameterization": [
            {"target": "R1", "value": "10k", "basis": "手册", "evidence_pages": [8]}
        ],
        "expect": {"decoupling": True},
        "unresolved": [],
        "notes": [],
    }
    plan.update(overrides)
    return plan


class FakeRunner:
    def __init__(self, replies: list[str]) -> None:
        self.replies = list(replies)
        self.calls: list[str] = []

    def __call__(self, system_prompt: str, user_prompt: str, work_dir: Path) -> str:
        self.calls.append(user_prompt)
        return self.replies.pop(0)


def fake_catalog_builder(path: Path) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = catalog_stub()
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def _fake_component_catalog(design: dict, spec: dict, requirement: str, path: Path) -> dict:
    """为每个 part 造一个合格候选，模拟脚本生成的短名单。"""
    parts = []
    for index, part in enumerate(design.get("parts") or []):
        part_id = str(part.get("id"))
        locked = part_id == "U1"
        package = "SOP8" if locked else component_catalog.package_key(
            part.get("footprint") or "0603"
        )
        lcsc = LCSC if locked else f"C{10000 + index}"
        kind = "ic" if locked else component_catalog._infer_kind(
            part, ic_ref="U1", spec=spec
        )
        parts.append(
            {
                "part_id": part_id,
                "kind": kind,
                "value": part.get("value"),
                "package": package or "0603",
                "locked": locked,
                "query": lcsc,
                "candidates": [
                    {
                        "lcsc": lcsc,
                        "mpn": f"MPN{index}",
                        "kind": kind,
                        "package": package or "0603",
                        "component_library_type": "base",
                        "stock": 5000,
                        "unit_price": 0.001,
                        "attributes": {},
                        "preferred": True,
                        "smt": True,
                        "package_change": None,
                        "derating": {"status": "pass", "checks": [], "reason": ""},
                        "score": 0.0,
                        "eligible": True,
                    }
                ],
                "reject_reasons": [],
            }
        )
    catalog = {
        "generated_at": "2026-12-13T00:00:00+08:00",
        "lcsc": LCSC,
        "rules": {"quantity": 10},
        "net_voltages": {},
        "parts": parts,
        "unresolved": [],
        "notes": [],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    return catalog


def _selection_plan(catalog: dict) -> dict:
    selections = []
    for part in catalog.get("parts") or []:
        candidate = (part.get("candidates") or [{}])[0]
        selections.append(
            {
                "part_id": part["part_id"],
                "lcsc": candidate["lcsc"],
                "reason": "测试选择",
                "package_change": None,
            }
        )
    return {"selections": selections, "unresolved": [], "notes": []}


def _selection_for_ids(ids: list[str]) -> dict:
    return {
        "selections": [
            {
                "part_id": part_id,
                "lcsc": LCSC if part_id == "U1" else f"C{10000 + index}",
                "reason": "测试选择",
                "package_change": None,
            }
            for index, part_id in enumerate(ids)
        ],
        "unresolved": [],
        "notes": [],
    }


class FakeComponentClient:
    def __init__(self, *, offline: bool = False) -> None:
        self.offline = offline
        self.last_error = ""
        self.calls: list[list[str]] = []

    def resolve_devices(self, codes):
        self.calls.append(list(codes))
        if self.offline:
            self.last_error = "客户端不可用（测试）"
            return {}
        return {
            code: {
                "lcsc": code,
                "name": f"DEV_{code}",
                "symbol_name": f"DEV_{code}",
                "footprint_name": "TEST",
                "pin_numbers": ["1", "2"],
            }
            for code in codes
        }


def fake_applier(name: str, design_path: Path, params: dict, renames: dict) -> None:
    """模拟 recipe.js apply buck-5v 的 6 脚模板。"""
    assert name == "buck-5v"
    design = {
        "name": "C42376977-design",
        "parts": [
            {"id": "C1", "symbol": "CAP", "footprint": "C0603", "value": "10uF", "pins": {"1": "VIN", "2": "GND"}},
            {
                "id": "U1",
                "symbol": {"name": "BUCK_MOD_6P", "pins": ["1:VIN", "2:GND", "3:EN", "4:SW", "5:FB", "6:5V"]},
                "footprint": {"name": "BUCK_MOD_6P", "pads": [[i, 0, 0, 10, 10] for i in range(1, 7)]},
                "value": "12V→5V",
                "pins": {"1": "VIN", "2": "GND", "3": "VIN", "4": "SW_PHASE", "5": "FB", "6": "5V"},
            },
            {"id": "L1", "symbol": "IND", "footprint": "L0603", "value": "10uH", "pins": {"1": "SW_PHASE", "2": "5V"}},
            {"id": "R1", "symbol": "RES", "footprint": "R0603", "value": "100k", "pins": {"1": "5V", "2": "FB"}},
            {"id": "R2", "symbol": "RES", "footprint": "R0603", "value": "33k", "pins": {"1": "FB", "2": "GND"}},
            {"id": "C2", "symbol": "CAP", "footprint": "C0603", "value": "22uF", "pins": {"1": "5V", "2": "GND"}},
        ],
        "blocks": [{"title": "BUCK CONVERTER", "parts": ["C1", "U1", "L1", "R1", "R2", "C2"]}],
        "powers": {"VIN": "up", "GND": "down", "5V": "up"},
        "expect": {"divider": [{"input": "5V", "output": "FB", "top": "R1", "bottom": "R2", "vref": 1.24}]},
    }
    design_path.write_text(json.dumps(design, ensure_ascii=False), encoding="utf-8")


def fake_split_block_applier(
    name: str, design_path: Path, params: dict, renames: dict
) -> None:
    """模拟 recipe 合并后出现多个 block（应被代码校验拒绝）。"""
    fake_applier(name, design_path, params, renames)
    design = json.loads(design_path.read_text(encoding="utf-8"))
    part_ids = [part["id"] for part in design["parts"]]
    design["blocks"] = [
        {"title": "BUCK CONVERTER", "parts": part_ids[:3]},
        {"title": "OUTPUT + FEEDBACK", "parts": part_ids[3:]},
    ]
    design_path.write_text(json.dumps(design, ensure_ascii=False), encoding="utf-8")


def make_node2(tmp_path: Path, spec: dict | None = None) -> Path:
    work = tmp_path / "work"
    target = work / LCSC
    target.mkdir(parents=True)
    (target / "datasheet.json").write_text(
        json.dumps(spec or spec_8pin(), ensure_ascii=False), encoding="utf-8"
    )
    (target / "extraction_report.json").write_text(
        json.dumps({"status": "ok", "conflicts": [], "missing": []}),
        encoding="utf-8",
    )
    (target / "requirement.json").write_text(
        json.dumps({"requirement": "12V to 5V 2A DCDC"}), encoding="utf-8"
    )
    return work


def state_for(work: Path, tmp_path: Path) -> dict:
    return {
        "lcsc": LCSC,
        "work_dir": str(work),
        "out_dir": str(tmp_path / "out"),
    }


# ---------------------------------------------------------------------------
# plan 校验
# ---------------------------------------------------------------------------
def test_valid_recipe_plan_passes() -> None:
    assert n3.validate_plan(plan_recipe(), spec=spec_8pin(), catalog=catalog_stub()) == []


def test_custom_plan_requires_exactly_one_block() -> None:
    plan = plan_recipe()
    plan["strategy"] = "custom"
    plan["base_recipes"] = []
    plan["parameterization"] = []
    plan["expect"] = {}
    plan["custom_design"] = {
        "parts": [{"id": "U1", "symbol": "BUCK_MOD_6P", "pins": {"1": "VIN"}}],
        "blocks": [
            {"title": "BUCK CONVERTER", "parts": ["U1"]},
            {"title": "OUTPUT", "parts": ["U1"]},
        ],
        "powers": {"VIN": "up", "GND": "down"},
    }
    errors = n3.validate_plan(plan, spec=spec_8pin(), catalog=catalog_stub())
    assert any("只能有一个 block" in item and "2 个" in item for item in errors)

    plan["custom_design"]["blocks"] = []
    errors = n3.validate_plan(plan, spec=spec_8pin(), catalog=catalog_stub())
    assert any("只能有一个 block" in item and "0 个" in item for item in errors)

    plan["custom_design"]["blocks"] = [{"title": "BUCK CONVERTER", "parts": ["U1"]}]
    errors = n3.validate_plan(plan, spec=spec_8pin(), catalog=catalog_stub())
    assert not any("只能有一个 block" in item for item in errors)


def test_recipe_plan_rejects_multi_block_recipe() -> None:
    catalog = catalog_stub()
    catalog["recipes"][0]["blocks"] = ["BUCK CONVERTER", "OUTPUT + FEEDBACK"]
    errors = n3.validate_plan(plan_recipe(), spec=spec_8pin(), catalog=catalog)
    assert any("只能有一个 block" in item and "2 个" in item for item in errors)

    two_recipes = plan_recipe()
    two_recipes["base_recipes"] = [
        {"name": "buck-5v", "params": {}, "net_renames": {}},
        {"name": "ldo-3v3", "params": {}, "net_renames": {}},
    ]
    errors = n3.validate_plan(
        two_recipes, spec=spec_8pin(), catalog=catalog_stub()
    )
    assert any("只能有一个 block" in item and "2 个" in item for item in errors)


def test_unknown_recipe_rejected() -> None:
    plan = plan_recipe()
    plan["base_recipes"][0]["name"] = "buck-12v"
    errors = n3.validate_plan(plan, spec=spec_8pin(), catalog=catalog_stub())
    assert any("不在 recipe_catalog" in item for item in errors)


def test_topology_mismatch_rejected() -> None:
    plan = plan_recipe(topology="boost")
    errors = n3.validate_plan(plan, spec=spec_8pin(), catalog=catalog_stub())
    assert any("topology" in item for item in errors)


def test_ic_lcsc_and_pin_set_must_match() -> None:
    plan = plan_recipe()
    plan["ic_binding"]["lcsc"] = "C999999"
    plan["ic_binding"]["pins"].pop("8")
    plan["ic_binding"]["pins"]["9"] = "NC"
    errors = n3.validate_plan(plan, spec=spec_8pin(), catalog=catalog_stub())
    assert any("ic_binding.lcsc" in item for item in errors)
    assert any("引脚号必须" in item and "缺少" in item for item in errors)
    assert any("多出" in item for item in errors)


def test_geometry_keys_and_unresolved_rejected() -> None:
    plan = plan_recipe()
    plan["custom_design"] = {"parts": [{"id": "U1", "pins": {"1": "VIN"}}], "sch": {}}
    plan["unresolved"] = [{"item": "补偿", "reason": "手册未给"}]
    errors = n3.validate_plan(plan, spec=spec_8pin(), catalog=catalog_stub())
    assert any("几何字段" in item for item in errors)
    assert any("unresolved 非空" in item for item in errors)


def test_recipe_and_custom_are_mutually_exclusive() -> None:
    plan = plan_recipe()
    plan["custom_design"] = {
        "parts": [{"id": "C4", "symbol": "CAP", "pins": {"1": "SS", "2": "GND"}}]
    }
    errors = n3.validate_plan(plan, spec=spec_8pin(), catalog=catalog_stub())
    assert any("二选一" in item for item in errors)

    custom_plan = {
        "strategy": "custom",
        "topology": "buck",
        "base_recipes": [{"name": "buck-5v"}],
        "custom_design": {"parts": [{"id": "U1", "pins": {"1": "VIN"}}]},
        "ic_binding": {
            "ref": "U1",
            "lcsc": LCSC,
            "device": "XXL1509-5.0",
            "pins": {pin["num"]: "VIN" for pin in spec_8pin()["pins"]},
        },
        "unresolved": [],
    }
    errors = n3.validate_plan(
        custom_plan, spec=spec_8pin(), catalog=catalog_stub()
    )
    assert any("不应再给 base_recipes" in item for item in errors)


def test_recipe_plan_cannot_parameterize_custom_only_part() -> None:
    plan = plan_recipe()
    plan["custom_design"] = {
        "parts": [{"id": "C4", "symbol": "CAP", "pins": {"1": "SS", "2": "GND"}}]
    }
    plan["parameterization"] = [{"target": "C4", "value": "22nF"}]
    errors = n3.validate_plan(plan, spec=spec_8pin(), catalog=catalog_stub())
    assert any("C4" in item and "不在候选" in item for item in errors)


def test_parameterization_target_and_value_checked() -> None:
    plan = plan_recipe()
    plan["parameterization"] = [
        {"target": "R9", "value": "10k"},
        {"target": "R1", "value": "按公式计算"},
    ]
    errors = n3.validate_plan(plan, spec=spec_8pin(), catalog=catalog_stub())
    assert any("R9" in item for item in errors)
    assert any("不是可解析的值" in item for item in errors)


def test_custom_plan_requires_parts_and_pins() -> None:
    plan = {
        "strategy": "custom",
        "topology": "buck",
        "custom_design": {
            "parts": [
                {"id": "U1", "pins": {"1": "VIN"}},
                {"id": "U1", "value": "x"},
            ]
        },
        "ic_binding": {
            "ref": "U1",
            "lcsc": LCSC,
            "device": "XXL1509-5.0",
            "pins": {"1": "VIN"},
        },
        "unresolved": [],
    }
    errors = n3.validate_plan(plan, spec=spec_8pin(), catalog=catalog_stub())
    assert any("id 重复" in item for item in errors)
    assert any("缺少 pins" in item for item in errors)


def test_parse_agent_json_tolerates_fence() -> None:
    text = "说明\n```json\n{\"strategy\": \"custom\"}\n```\n尾注"
    assert n3.parse_agent_json(text)["strategy"] == "custom"
    with pytest.raises(n3.PlanError):
        n3.parse_agent_json("不是 JSON")


# ---------------------------------------------------------------------------
# 组装
# ---------------------------------------------------------------------------
def test_apply_plan_adapts_8pin_ic(tmp_path: Path) -> None:
    design_path = tmp_path / "design.json"
    design, notes = n3.apply_plan(
        plan_recipe(),
        spec=spec_8pin(),
        lcsc=LCSC,
        design_path=design_path,
        applier=fake_applier,
    )
    assert design["parts"]
    u1 = next(part for part in design["parts"] if part["id"] == "U1")
    assert set(u1["pins"]) == {str(index) for index in range(1, 9)}
    assert u1["lcsc"] == LCSC
    assert len(u1["symbol"]["pins"]) == 8
    assert u1["footprint"] == {"auto": "SOP", "pins": 8}
    assert notes
    by_id = {part["id"]: part for part in design["parts"]}
    assert by_id["R1"]["value"] == "10k"
    assert design["expect"]["decoupling"] is True
    # recipe 自带 divider 保留，plan 的新键合并进来
    assert design["expect"]["divider"]


def test_apply_plan_replaces_unresolvable_ic_footprint(tmp_path: Path) -> None:
    plan = {
        "strategy": "custom",
        "topology": "buck",
        "custom_design": {
            "parts": [
                {
                    "id": "U1",
                    "symbol": {
                        "name": "MP2338_8P",
                        "pins": [f"{index}:P{index}" for index in range(1, 9)],
                    },
                    "footprint": "SOT583",
                    "value": "MP2338GTL",
                    "pins": {"1": "VIN"},
                }
            ],
            "blocks": [{"title": "BUCK", "parts": ["U1"]}],
        },
        "ic_binding": {
            "ref": "U1",
            "lcsc": LCSC,
            "device": "MP2338GTL",
            "pins": {pin["num"]: "GND" for pin in spec_8pin()["pins"]},
        },
        "unresolved": [],
    }
    design, notes = n3.apply_plan(
        plan, spec=spec_8pin(), lcsc=LCSC, design_path=tmp_path / "d.json"
    )
    u1 = design["parts"][0]
    assert u1["symbol"]["name"] == "MP2338_8P"  # 引脚数已匹配，不重建符号
    assert u1["footprint"] == {"auto": "SOP", "pins": 8}
    assert any("SOT583" in item for item in notes)


def test_apply_plan_maps_unknown_passive_footprints(tmp_path: Path) -> None:
    plan = {
        "strategy": "custom",
        "topology": "buck",
        "custom_design": {
            "parts": [
                {
                    "id": "U1",
                    "symbol": "MP2338_8P",
                    "footprint": "SOT583",
                    "value": "MP2338GTL",
                    "pins": {"1": "VIN"},
                },
                {
                    "id": "C1A",
                    "symbol": "CAP",
                    "footprint": "C1206",
                    "value": "22uF",
                    "pins": {"1": "VIN", "2": "GND"},
                },
            ],
            "blocks": [{"title": "BUCK", "parts": ["U1", "C1A"]}],
        },
        "ic_binding": {
            "ref": "U1",
            "lcsc": LCSC,
            "device": "MP2338GTL",
            "pins": {pin["num"]: "GND" for pin in spec_8pin()["pins"]},
        },
        "unresolved": [],
    }
    design, notes = n3.apply_plan(
        plan, spec=spec_8pin(), lcsc=LCSC, design_path=tmp_path / "d.json"
    )
    by_id = {part["id"]: part for part in design["parts"]}
    assert by_id["C1A"]["footprint"] == "C0603"
    assert any("C1206" in item for item in notes)


def test_apply_plan_custom_preserves_parts(tmp_path: Path) -> None:
    plan = {
        "strategy": "custom",
        "topology": "buck",
        "custom_design": {
            "parts": [
                {
                    "id": "U1",
                    "symbol": "BUCK_MOD_6P",
                    "footprint": "SOIC-8",
                    "value": "XXL1509-5.0",
                    "pins": {"1": "VIN"},
                }
            ],
            "blocks": [{"title": "BUCK", "parts": ["U1"]}],
            "powers": {"VIN": "up", "GND": "down"},
        },
        "ic_binding": {
            "ref": "U1",
            "lcsc": LCSC,
            "device": "XXL1509-5.0",
            "pins": {pin["num"]: "GND" for pin in spec_8pin()["pins"]},
        },
        "unresolved": [],
    }
    design, _ = n3.apply_plan(
        plan, spec=spec_8pin(), lcsc=LCSC, design_path=tmp_path / "d.json"
    )
    assert design["name"] == f"{LCSC}-design"
    assert len(design["parts"][0]["symbol"]["pins"]) == 8


def test_apply_plan_single_block_and_no_io_connectors(tmp_path: Path) -> None:
    """节点 3 输出只有一个 block，且不放输入/输出连接器（只用 VIN / 实际电压网络名）。"""
    plan = {
        "strategy": "custom",
        "topology": "buck",
        "custom_design": {
            "parts": [
                {
                    "id": "U1",
                    "symbol": "BUCK_MOD_6P",
                    "footprint": "SOT23-6",
                    "value": "XXL1509-5.0",
                    "pins": {"1": "VIN"},
                },
                {
                    "id": "C1",
                    "symbol": "CAP",
                    "footprint": "C0603",
                    "value": "10uF",
                    "pins": {"1": "VIN", "2": "GND"},
                },
                {
                    "id": "J1",
                    "symbol": {
                        "name": "HDR_2P_IN",
                        "designator": "J",
                        "pins": ["1:VIN", "2:GND"],
                    },
                    "footprint": "HDR",
                    "value": "IN",
                    "pins": {"1": "VIN", "2": "GND"},
                },
                {
                    "id": "J2",
                    "symbol": {
                        "name": "HDR_2P_OUT",
                        "designator": "J",
                        "pins": ["1:5V", "2:GND"],
                    },
                    "footprint": "HDR",
                    "value": "OUT",
                    "pins": {"1": "5V", "2": "GND"},
                },
            ],
            "blocks": [
                {"title": "BUCK CONVERTER", "parts": ["U1", "C1", "J1", "J2"]},
            ],
            "powers": {"VIN": "up", "5V": "up", "GND": "down"},
        },
        "ic_binding": {
            "ref": "U1",
            "lcsc": LCSC,
            "device": "XXL1509-5.0",
            "pins": {pin["num"]: "VIN" for pin in spec_8pin()["pins"]},
        },
        "unresolved": [],
    }

    design, notes = n3.apply_plan(
        plan, spec=spec_8pin(), lcsc=LCSC, design_path=tmp_path / "d.json"
    )

    ids = [part["id"] for part in design["parts"]]
    assert ids == ["U1", "C1"]
    assert design["blocks"] == [
        {"title": "BUCK CONVERTER", "parts": ["U1", "C1"]}
    ]
    assert design["powers"] == {"VIN": "up", "5V": "up", "GND": "down"}
    assert any("连接器" in item and "J1" in item for item in notes)
    assert any("单 block" in item for item in notes)


def test_apply_plan_recipe_rejects_multiple_blocks(tmp_path: Path) -> None:
    """recipe 合并出的多个 block 不再悄悄合并，必须报错提示 agent。"""
    with pytest.raises(n3.ApplyError) as excinfo:
        n3.apply_plan(
            plan_recipe(),
            spec=spec_8pin(),
            lcsc=LCSC,
            design_path=tmp_path / "d.json",
            applier=fake_split_block_applier,
        )
    assert "只能有一个 block" in str(excinfo.value)
    assert "2 个" in str(excinfo.value)


def test_apply_plan_drops_ns_optional_parts(tmp_path: Path) -> None:
    plan = {
        "strategy": "custom",
        "topology": "buck",
        "custom_design": {
            "parts": [
                {
                    "id": "U1",
                    "symbol": "BUCK_MOD_6P",
                    "footprint": "SOT23-6",
                    "value": "XXL1509-5.0",
                    "pins": {"1": "VIN"},
                },
                {
                    "id": "C6",
                    "symbol": "CAP",
                    "footprint": "C0603",
                    "value": "NS",
                    "pins": {"1": "COMP", "2": "GND"},
                },
            ],
            "blocks": [{"title": "BUCK", "parts": ["U1", "C6"]}],
            "powers": {"VIN": "up", "GND": "down"},
        },
        "ic_binding": {
            "ref": "U1",
            "lcsc": LCSC,
            "device": "XXL1509-5.0",
            "pins": {pin["num"]: "GND" for pin in spec_8pin()["pins"]},
        },
        "unresolved": [],
    }
    design, notes = n3.apply_plan(
        plan, spec=spec_8pin(), lcsc=LCSC, design_path=tmp_path / "d.json"
    )
    assert [part["id"] for part in design["parts"]] == ["U1"]
    assert design["blocks"] == [{"title": "BUCK", "parts": ["U1"]}]
    assert any("不贴装" in item and "C6" in item for item in notes)


def test_connectivity_catches_missing_recipe_periphery() -> None:
    design = {
        "parts": [
            {"id": "U1", "pins": {"1": "VIN", "2": "BST", "3": "GND"}},
            {"id": "C1", "pins": {"1": "VIN", "2": "GND"}},
        ]
    }
    spec = {
        "pins": [
            {"num": "1", "name": "VIN"},
            {"num": "2", "name": "BST"},
            {"num": "3", "name": "GND"},
        ],
        "app_circuit": {
            "components": [
                {"ref": "C3", "kind": "capacitor", "value": "0.1uF", "connects": ["BST", "SW"]}
            ]
        },
    }
    errors = n3.validate_design_connectivity(design, spec=spec, ic_ref="U1")
    assert any("BST" in item and "一个引脚" in item for item in errors)
    assert any("BST" in item and "没有非 IC 器件" in item for item in errors)


def test_connectivity_accepts_fully_connected_design() -> None:
    design = {
        "parts": [
            {"id": "U1", "pins": {"1": "VIN", "2": "SW", "3": "GND"}},
            {"id": "L1", "pins": {"1": "SW", "2": "5V"}},
            {"id": "C1", "pins": {"1": "VIN", "2": "GND"}},
            {"id": "C2", "pins": {"1": "5V", "2": "GND"}},
        ]
    }
    spec = {
        "pins": [
            {"num": "1", "name": "VIN"},
            {"num": "2", "name": "SW"},
            {"num": "3", "name": "GND"},
        ],
        "app_circuit": {
            "components": [
                {"ref": "L1", "kind": "inductor", "value": "10uH", "connects": ["SW", "VOUT"]}
            ]
        },
    }
    assert n3.validate_design_connectivity(design, spec=spec, ic_ref="U1") == []


# ---------------------------------------------------------------------------
# select 编排
# ---------------------------------------------------------------------------
def test_select_success(tmp_path: Path) -> None:
    work = make_node2(tmp_path)
    selection = _selection_for_ids(["C1", "U1", "L1", "R1", "R2", "C2"])
    runner = FakeRunner([json.dumps(plan_recipe()), json.dumps(selection)])
    client = FakeComponentClient()
    result = n3.select(
        state_for(work, tmp_path),
        runner=runner,
        catalog_builder=fake_catalog_builder,
        applier=fake_applier,
        component_catalog_builder=_fake_component_catalog,
        component_client=client,
    )
    assert result["status"] == "ok"
    assert result["recipe_plan"]["strategy"] == "recipe"
    assert result["design"]["parts"]
    assert result["bom"] and len(result["bom"]) == 6
    by_id = {part["id"]: part for part in result["design"]["parts"]}
    assert by_id["U1"]["lcsc"] == LCSC
    assert all(part.get("lcsc") for part in result["design"]["parts"])
    assert all(part.get("ic") for part in result["design"]["parts"])
    assert "footprint" not in by_id["U1"]
    report = result["recipe_report"]
    assert report["status"] == "ok"
    assert report["attempts"] == 1
    assert report["selection_attempts"] == 1
    assert report["mode"] == "production"
    assert report["bom_purchasable"] is True
    assert report["parts_with_lcsc"] == 6
    assert Path(report["plan_path"]).is_file()
    assert Path(report["design_path"]).is_file()
    assert Path(report["bom_path"]).is_file()
    assert Path(report["component_catalog_path"]).is_file()
    assert Path(report["recipe_path"]).is_file()
    assert "C10000" in Path(report["bom_path"]).read_text(encoding="utf-8-sig")
    assert len(report["timings"]["agent_seconds"]) == 1
    assert len(report["timings"]["selection_agent_seconds"]) == 1


def test_select_retries_after_plan_validation_error(tmp_path: Path) -> None:
    work = make_node2(tmp_path)
    bad = plan_recipe(topology="boost")
    selection = _selection_for_ids(["C1", "U1", "L1", "R1", "R2", "C2"])
    runner = FakeRunner(
        [json.dumps(bad), json.dumps(plan_recipe()), json.dumps(selection)]
    )
    result = n3.select(
        state_for(work, tmp_path),
        runner=runner,
        catalog_builder=fake_catalog_builder,
        applier=fake_applier,
        component_catalog_builder=_fake_component_catalog,
        component_client=FakeComponentClient(),
    )
    assert result["status"] == "ok"
    assert result["recipe_report"]["attempts"] == 2
    assert len(runner.calls) == 3
    assert "错误如下" in runner.calls[1]


def test_select_retries_with_one_block_hint(tmp_path: Path) -> None:
    """plan 校验发现多个 block 时，重试提示必须包含「只能有一个 block」。"""
    work = make_node2(tmp_path)
    bad = plan_recipe()
    bad["strategy"] = "custom"
    bad["base_recipes"] = []
    bad["parameterization"] = []
    bad["expect"] = {}
    bad["custom_design"] = {
        "parts": [{"id": "U1", "symbol": "BUCK_MOD_6P", "pins": {"1": "VIN"}}],
        "blocks": [
            {"title": "BUCK CONVERTER", "parts": ["U1"]},
            {"title": "OUTPUT", "parts": ["U1"]},
        ],
        "powers": {"VIN": "up", "GND": "down"},
    }
    selection = _selection_for_ids(["C1", "U1", "L1", "R1", "R2", "C2"])
    runner = FakeRunner(
        [json.dumps(bad), json.dumps(plan_recipe()), json.dumps(selection)]
    )
    result = n3.select(
        state_for(work, tmp_path),
        runner=runner,
        catalog_builder=fake_catalog_builder,
        applier=fake_applier,
        component_catalog_builder=_fake_component_catalog,
        component_client=FakeComponentClient(),
    )
    assert result["status"] == "ok"
    assert result["recipe_report"]["attempts"] == 2
    assert "只能有一个 block" in runner.calls[1]


def test_select_retries_after_multi_block_recipe_generation(tmp_path: Path) -> None:
    """recipe 生成出多个 block 时，错误要作为重试提示回给 agent。"""
    work = make_node2(tmp_path)
    selection = _selection_for_ids(["C1", "U1", "L1", "R1", "R2", "C2"])
    calls = {"count": 0}

    def flaky_applier(name: str, design_path: Path, params: dict, renames: dict) -> None:
        calls["count"] += 1
        if calls["count"] == 1:
            fake_split_block_applier(name, design_path, params, renames)
        else:
            fake_applier(name, design_path, params, renames)

    runner = FakeRunner(
        [json.dumps(plan_recipe()), json.dumps(plan_recipe()), json.dumps(selection)]
    )
    result = n3.select(
        state_for(work, tmp_path),
        runner=runner,
        catalog_builder=fake_catalog_builder,
        applier=flaky_applier,
        component_catalog_builder=_fake_component_catalog,
        component_client=FakeComponentClient(),
    )
    assert result["status"] == "ok"
    assert result["recipe_report"]["attempts"] == 2
    assert "只能有一个 block" in runner.calls[1]
    assert result["design"]["blocks"] and len(result["design"]["blocks"]) == 1


def test_select_unresolved_needs_human(tmp_path: Path) -> None:
    work = make_node2(tmp_path)
    plan = plan_recipe()
    plan["unresolved"] = [{"item": "vref", "reason": "手册未给"}]
    runner = FakeRunner([json.dumps(plan), json.dumps(plan)])
    result = n3.select(
        state_for(work, tmp_path),
        runner=runner,
        catalog_builder=fake_catalog_builder,
        applier=fake_applier,
        component_catalog_builder=_fake_component_catalog,
        component_client=FakeComponentClient(),
    )
    assert result["status"] == "needs_human"
    assert result["recipe_report"]["unresolved"]
    assert (tmp_path / "out" / LCSC / "recipe_plan.invalid.json").is_file()


def test_select_fails_when_agent_output_unparseable(tmp_path: Path) -> None:
    work = make_node2(tmp_path)
    runner = FakeRunner(["不是 JSON", "仍然不是 JSON"])
    result = n3.select(
        state_for(work, tmp_path),
        runner=runner,
        catalog_builder=fake_catalog_builder,
        applier=fake_applier,
        component_catalog_builder=_fake_component_catalog,
        component_client=FakeComponentClient(),
    )
    assert result["status"] == "failed"


def test_select_rejects_node2_needs_human(tmp_path: Path) -> None:
    work = make_node2(tmp_path)
    report = json.loads(
        (work / LCSC / "extraction_report.json").read_text(encoding="utf-8")
    )
    report["status"] = "needs_human"
    report["conflicts"] = [{"kind": "value", "detail": "x"}]
    (work / LCSC / "extraction_report.json").write_text(
        json.dumps(report, ensure_ascii=False), encoding="utf-8"
    )
    result = n3.select(
        state_for(work, tmp_path),
        runner=FakeRunner([]),
        catalog_builder=fake_catalog_builder,
    )
    assert result["status"] == "failed"
    assert "节点 2 未通过硬门" in result["error"]


def test_select_component_catalog_unresolved_needs_human(tmp_path: Path) -> None:
    work = make_node2(tmp_path)

    def unresolved_catalog(design, spec, requirement, path):
        catalog = _fake_component_catalog(design, spec, requirement, path)
        catalog["unresolved"] = [{"part_id": "C1", "reason": "库存不足"}]
        path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
        return catalog

    runner = FakeRunner([json.dumps(plan_recipe())])
    result = n3.select(
        state_for(work, tmp_path),
        runner=runner,
        catalog_builder=fake_catalog_builder,
        applier=fake_applier,
        component_catalog_builder=unresolved_catalog,
        component_client=FakeComponentClient(),
    )
    assert result["status"] == "needs_human"
    assert result["recipe_report"]["selection_attempts"] == 0
    assert "库存不足" in result["error"]


def test_select_retries_bad_bom_plan(tmp_path: Path) -> None:
    work = make_node2(tmp_path)
    bad = {"selections": [], "unresolved": []}
    good = _selection_for_ids(["C1", "U1", "L1", "R1", "R2", "C2"])
    runner = FakeRunner(
        [json.dumps(plan_recipe()), json.dumps(bad), json.dumps(good)]
    )
    result = n3.select(
        state_for(work, tmp_path),
        runner=runner,
        catalog_builder=fake_catalog_builder,
        applier=fake_applier,
        component_catalog_builder=_fake_component_catalog,
        component_client=FakeComponentClient(),
    )
    assert result["status"] == "ok"
    assert result["recipe_report"]["selection_attempts"] == 2


def test_select_offline_mode_keeps_inline_parts(tmp_path: Path) -> None:
    work = make_node2(tmp_path)
    selection = _selection_for_ids(["C1", "U1", "L1", "R1", "R2", "C2"])
    runner = FakeRunner([json.dumps(plan_recipe()), json.dumps(selection)])
    result = n3.select(
        state_for(work, tmp_path),
        runner=runner,
        catalog_builder=fake_catalog_builder,
        applier=fake_applier,
        component_catalog_builder=_fake_component_catalog,
        component_client=FakeComponentClient(offline=True),
    )
    assert result["status"] == "ok"
    assert result["recipe_report"]["mode"] == "offline"
    assert result["recipe_report"]["bom_purchasable"] is False
    by_id = {part["id"]: part for part in result["design"]["parts"]}
    assert by_id["C1"]["lcsc"] == "C10000"
    assert "symbol" in by_id["C1"]


def test_prompt_allows_web_search_and_read_image_but_keeps_ic_lock() -> None:
    assert "web_search" in n3.SYSTEM_PROMPT
    assert "read_image" in n3.SYSTEM_PROMPT
    assert "ic_binding.lcsc" in n3.SYSTEM_PROMPT
    assert "datasheet.json.part.lcsc" in n3.SYSTEM_PROMPT
    prompt = n3.build_user_prompt(
        lcsc=LCSC,
        requirement="12V to 5V 2A DCDC",
        datasheet_path="d.json",
        catalog_path="c.json",
        design_base_path="base.json",
        recipe_names=["buck-5v"],
        pages_path="/tmp/pages",
    )
    assert "web_search" in prompt
    assert "/tmp/pages" in prompt


def test_select_materializes_node2_pages_for_image_recognition(tmp_path: Path) -> None:
    work = make_node2(tmp_path)
    pages = tmp_path / "node2" / LCSC / "pages"
    pages.mkdir(parents=True)
    (pages / "page-001.png").write_bytes(b"fake-png")
    selection = _selection_for_ids(["C1", "U1", "L1", "R1", "R2", "C2"])
    runner = FakeRunner([json.dumps(plan_recipe()), json.dumps(selection)])
    result = n3.select(
        state_for(work, tmp_path),
        runner=runner,
        catalog_builder=fake_catalog_builder,
        applier=fake_applier,
        component_catalog_builder=_fake_component_catalog,
        component_client=FakeComponentClient(),
    )
    assert result["status"] == "ok"
    out_pages = tmp_path / "out" / LCSC / "pages"
    assert (out_pages / "page-001.png").is_file()
    assert str(out_pages.resolve()) in runner.calls[0]
    assert "web_search" in runner.calls[0]
    assert result["recipe_report"]["pages_path"] == str(out_pages.resolve())


def test_node3_profile_enables_web_and_image_without_shell_or_writes() -> None:
    profile = (
        Path(__file__).resolve().parents[1]
        / "dsh"
        / "profiles"
        / "node3"
        / "cordis.patch.yml"
    )
    text = profile.read_text(encoding="utf-8")
    assert "readImage: true" in text
    for plugin in (
        "@deepseek-ai/dsh-web",
        "@deepseek-ai/dsh-web-deepseek-api",
        "@deepseek-ai/dsh-tool-web",
    ):
        assert plugin in text
    for disabled in (
        "persistent-pwsh",
        "persistent-bash",
        "terminal-pwsh",
        "terminal-bash",
    ):
        assert f"- id: {disabled}\n  disabled: true" in text
    assert "write: false" in text
    assert "edit: false" in text
    assert "mode: read-only" in text


# ---------------------------------------------------------------------------
# 真实 recipe / build.js（需要 node；离线）
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not NODE_AVAILABLE, reason="需要 node 才能跑 recipe.js / build.js")
def test_recipe_catalog_has_all_templates(tmp_path: Path) -> None:
    catalog = build_catalog(tmp_path / "recipe_catalog.json")
    assert catalog["recipe_count"] >= 20
    names = {item["name"] for item in catalog["recipes"]}
    assert "buck-5v" in names
    for item in catalog["recipes"]:
        assert item["parts"]
        assert item["nets"]


@pytest.mark.skipif(not NODE_AVAILABLE, reason="需要 node 才能跑 recipe.js / build.js")
def test_apply_8pin_ic_and_geometry_with_real_recipe(tmp_path: Path) -> None:
    design_path = tmp_path / "design.json"
    plan = {
        "strategy": "recipe",
        "topology": "buck",
        "base_recipes": [{"name": "ldo-ams1117-3v3"}],
        "ic_binding": {
            "ref": "U1",
            "lcsc": LCSC,
            "device": "XXL1509-5.0",
            "pins": {
                "1": "VIN",
                "2": "GND",
                "3": "VIN",
                "4": "SW_PHASE",
                "5": "FB",
                "6": "5V",
                "7": "GND",
                "8": "GND",
            },
        },
        "unresolved": [],
    }
    design, notes = n3.apply_plan(
        plan,
        spec=spec_8pin(),
        lcsc=LCSC,
        design_path=design_path,
        base=skill_dir(),
    )
    assert notes
    u1 = next(part for part in design["parts"] if part["id"] == "U1")
    assert len(u1["symbol"]["pins"]) == 8
    assert len(design["blocks"]) == 1
    errors = n3.run_geometry_check(design_path, tmp_path / "proj")
    assert errors == [], errors


@pytest.mark.skipif(not NODE_AVAILABLE, reason="需要 node 才能跑 recipe.js / build.js")
def test_apply_and_geometry_with_real_recipe(tmp_path: Path) -> None:
    design_path = tmp_path / "design.json"
    spec = spec_6pin()
    # 6 脚模板：映射到 recipe 的 VIN/GND/EN/SW_PHASE/FB/5V
    binding = {
        "1": "VIN",
        "2": "GND",
        "3": "VIN",
        "4": "SW_PHASE",
        "5": "FB",
        "6": "5V",
    }
    plan = {
        "strategy": "recipe",
        "topology": "buck",
        "base_recipes": [{"name": "buck-5v"}],
        "ic_binding": {
            "ref": "U1",
            "lcsc": LCSC,
            "device": "XXL1509-5.0",
            "pins": binding,
        },
        "unresolved": [],
    }
    # buck-5v 模板自带 2 个 block，现在由代码硬校验拒绝并提示「只能有一个 block」。
    with pytest.raises(n3.ApplyError) as excinfo:
        n3.apply_plan(
            plan,
            spec=spec,
            lcsc=LCSC,
            design_path=design_path,
            base=skill_dir(),
        )
    assert "只能有一个 block" in str(excinfo.value)


@pytest.mark.skipif(not NODE_AVAILABLE, reason="需要 node 才能跑 recipe.js / build.js")
def test_apply_and_geometry_with_real_single_block_recipe(tmp_path: Path) -> None:
    design_path = tmp_path / "design.json"
    spec = spec_6pin()
    plan = {
        "strategy": "recipe",
        "topology": "buck",
        "base_recipes": [{"name": "ldo-ams1117-3v3"}],
        "ic_binding": {
            "ref": "U1",
            "lcsc": LCSC,
            "device": "XXL1509-5.0",
            "pins": {
                "1": "VIN",
                "2": "GND",
                "3": "VIN",
                "4": "SW_PHASE",
                "5": "FB",
                "6": "5V",
            },
        },
        "unresolved": [],
    }
    design, notes = n3.apply_plan(
        plan,
        spec=spec,
        lcsc=LCSC,
        design_path=design_path,
        base=skill_dir(),
    )
    assert design["blocks"] == [
        {
            "title": "AMS1117-3.3 LDO",
            "parts": [part["id"] for part in design["parts"]],
        }
    ]
    assert not any("单 block" in item for item in notes)
    errors = n3.run_geometry_check(design_path, tmp_path / "proj")
    assert errors == [], errors
