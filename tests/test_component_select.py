"""节点 3 器件选择计划校验 / design 应用 / BOM 测试（离线）。"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from chipflow.workflow import component_select as cs

LCSC = "C1001"


def _design() -> dict:
    return {
        "name": f"{LCSC}-design",
        "parts": [
            {
                "id": "U1",
                "symbol": {"name": "U", "pins": ["1:VIN", "2:GND"]},
                "footprint": {"auto": "SOP", "pins": 8},
                "value": "MP2338",
                "pins": {"1": "VIN", "2": "GND"},
            },
            {
                "id": "C1",
                "symbol": "CAP",
                "footprint": "C0603",
                "value": "22uF",
                "pins": {"1": "VIN", "2": "GND"},
            },
            {
                "id": "R1",
                "symbol": "RES",
                "footprint": "R0603",
                "value": "90.9k",
                "pins": {"1": "5V", "2": "FB"},
            },
        ],
        "blocks": [{"title": "BUCK", "parts": ["U1", "C1", "R1"]}],
        "powers": {"VIN": "up", "GND": "down", "5V": "up"},
        "nets": {},
        "expect": {"decoupling": True},
    }


def _catalog() -> dict:
    return {
        "generated_at": "2026-12-13T00:00:00+08:00",
        "lcsc": LCSC,
        "rules": {"quantity": 10},
        "parts": [
            {
                "part_id": "U1",
                "kind": "ic",
                "value": "MP2338",
                "package": "SOP8",
                "locked": True,
                "candidates": [
                    {
                        "lcsc": LCSC,
                        "mpn": "MP2338GTL-Z",
                        "kind": "ic",
                        "package": "SOP8",
                        "component_library_type": "expand",
                        "stock": 2455,
                        "unit_price": 2.1414,
                        "eligible": True,
                    },
                    {
                        "lcsc": "C9999",
                        "mpn": "OTHER",
                        "kind": "ic",
                        "package": "SOP8",
                        "component_library_type": "expand",
                        "stock": 2455,
                        "unit_price": 2.0,
                        "eligible": True,
                    },
                ],
            },
            {
                "part_id": "C1",
                "kind": "capacitor",
                "value": "22uF",
                "package": "0603",
                "candidates": [
                    {
                        "lcsc": "C2001",
                        "mpn": "CL10A226",
                        "kind": "capacitor",
                        "package": "0603",
                        "component_library_type": "expand",
                        "stock": 5000,
                        "unit_price": 0.05,
                        "eligible": True,
                    },
                    {
                        "lcsc": "C2002",
                        "mpn": "GRM31",
                        "kind": "capacitor",
                        "package": "1206",
                        "component_library_type": "expand",
                        "stock": 5000,
                        "unit_price": 0.06,
                        "eligible": True,
                    },
                ],
            },
            {
                "part_id": "R1",
                "kind": "resistor",
                "value": "90.9k",
                "package": "0603",
                "candidates": [
                    {
                        "lcsc": "C4001",
                        "mpn": "0603WAF9092T5E",
                        "kind": "resistor",
                        "package": "0603",
                        "component_library_type": "base",
                        "stock": 113074,
                        "unit_price": 0.0016,
                        "eligible": True,
                    }
                ],
            },
        ],
        "unresolved": [],
        "notes": ["库存/价格为查询时快照"],
    }


def _plan(**overrides) -> dict:
    plan = {
        "selections": [
            {"part_id": "U1", "lcsc": LCSC, "reason": "主 IC 锁定", "package_change": None},
            {"part_id": "C1", "lcsc": "C2001", "reason": "0603 50V", "package_change": None},
            {"part_id": "R1", "lcsc": "C4001", "reason": "基础库", "package_change": None},
        ],
        "unresolved": [],
        "notes": [],
    }
    plan.update(overrides)
    return plan


def _spec() -> dict:
    return {"part": {"lcsc": LCSC, "topology": "buck"}}


def test_valid_selection_plan_passes() -> None:
    assert (
        cs.validate_selection_plan(
            _plan(), design=_design(), catalog=_catalog(), spec=_spec(), ic_ref="U1"
        )
        == []
    )


def test_selection_plan_rejects_missing_part() -> None:
    plan = _plan()
    plan["selections"] = plan["selections"][:2]
    errors = cs.validate_selection_plan(
        plan, design=_design(), catalog=_catalog(), spec=_spec(), ic_ref="U1"
    )
    assert any("漏掉 part" in item and "R1" in item for item in errors)


def test_selection_plan_rejects_candidate_outside_catalog() -> None:
    plan = _plan()
    plan["selections"][1]["lcsc"] = "C9999"
    errors = cs.validate_selection_plan(
        plan, design=_design(), catalog=_catalog(), spec=_spec(), ic_ref="U1"
    )
    assert any("不在候选短名单" in item for item in errors)


def test_selection_plan_rejects_main_ic_change() -> None:
    plan = _plan()
    plan["selections"][0]["lcsc"] = "C9999"
    errors = cs.validate_selection_plan(
        plan, design=_design(), catalog=_catalog(), spec=_spec(), ic_ref="U1"
    )
    assert any("主 IC" in item for item in errors)


def test_main_ic_package_change_is_ignored() -> None:
    plan = _plan()
    plan["selections"][0]["package_change"] = {
        "from": "SOP8",
        "to": "SOT-583",
        "reason": "主 IC 实际封装",
    }
    assert (
        cs.validate_selection_plan(
            plan, design=_design(), catalog=_catalog(), spec=_spec(), ic_ref="U1"
        )
        == []
    )


class FakeResolver:
    def __init__(self, devices: dict) -> None:
        self.devices = devices
        self.calls: list[list[str]] = []

    def resolve_devices(self, codes):
        self.calls.append(list(codes))
        return {code: self.devices.get(code) for code in codes}


def test_fallback_missing_devices_picks_resolvable_alternative() -> None:
    plan = _plan()
    plan["selections"][1]["lcsc"] = "C2001"
    catalog = _catalog()
    resolver = FakeResolver({"C2002": {"lcsc": "C2002", "name": "DEV_C2002"}})
    updated, devices, notes = cs.fallback_missing_devices(
        plan,
        design=_design(),
        catalog=catalog,
        devices={"C2001": None, LCSC: {"name": "DEV_U"}, "C4001": {"name": "DEV_R"}},
        resolver=resolver,
    )
    assert devices["C2002"]["name"] == "DEV_C2002"
    assert updated["selections"][1]["lcsc"] == "C2002"
    assert updated["selections"][1]["package_change"]["from"] == "0603"
    assert updated["selections"][1]["package_change"]["to"] == "1206"
    assert notes


def test_fallback_missing_devices_keeps_selection_without_alternative() -> None:
    plan = _plan()
    updated, devices, notes = cs.fallback_missing_devices(
        plan,
        design=_design(),
        catalog=_catalog(),
        devices={},
        resolver=FakeResolver({}),
    )
    assert updated["selections"] == plan["selections"]
    assert notes == []



def test_fallback_low_stock_selections_switches_non_ic_only() -> None:
    plan = _plan()
    catalog = _catalog()
    catalog["parts"][1]["candidates"][0]["stock"] = 2
    catalog["parts"][0]["candidates"][0]["stock"] = 1
    updated, notes = cs.fallback_low_stock_selections(
        plan, design=_design(), catalog=catalog, ic_ref="U1"
    )
    selections = {item["part_id"]: item for item in updated["selections"]}
    # 非主 IC 库存低于目标数量 10：换用库存更充足的 C2002，并记录封装变化。
    assert selections["C1"]["lcsc"] == "C2002"
    assert selections["C1"]["package_change"]["from"] == "0603"
    assert selections["C1"]["package_change"]["to"] == "1206"
    assert "库存不足" in selections["C1"]["reason"]
    # 主 IC 即使库存偏低也锁定不换。
    assert selections["U1"]["lcsc"] == LCSC
    assert notes


def test_selection_prompt_mentions_min_stock_two_and_switching_candidates() -> None:
    assert "min_stock=2" in cs.SYSTEM_PROMPT
    assert "库存更充足" in cs.SYSTEM_PROMPT


def test_selection_plan_rejects_geometry_and_unresolved() -> None:
    plan = _plan(sch={})
    errors = cs.validate_selection_plan(
        plan, design=_design(), catalog=_catalog(), spec=_spec(), ic_ref="U1"
    )
    assert any("几何字段" in item for item in errors)

    plan = _plan(unresolved=[{"part_id": "C1", "reason": "缺耐压"}])
    errors = cs.validate_selection_plan(
        plan, design=_design(), catalog=_catalog(), spec=_spec(), ic_ref="U1"
    )
    assert any("unresolved 非空" in item for item in errors)


def test_selection_plan_requires_package_change_when_package_differs() -> None:
    plan = _plan()
    plan["selections"][1]["lcsc"] = "C2002"
    errors = cs.validate_selection_plan(
        plan, design=_design(), catalog=_catalog(), spec=_spec(), ic_ref="U1"
    )
    assert any("必须写 package_change" in item for item in errors)

    plan["selections"][1]["package_change"] = {
        "from": "0603",
        "to": "1206",
        "reason": "0603 无 50V 22uF",
    }
    assert (
        cs.validate_selection_plan(
            plan, design=_design(), catalog=_catalog(), spec=_spec(), ic_ref="U1"
        )
        == []
    )


def test_selection_plan_rejects_value_change() -> None:
    plan = _plan()
    plan["selections"][2]["value"] = "100k"
    errors = cs.validate_selection_plan(
        plan, design=_design(), catalog=_catalog(), spec=_spec(), ic_ref="U1"
    )
    assert any("不允许改 value" in item for item in errors)


def test_apply_selection_production_mode() -> None:
    devices = {
        code: {"lcsc": code, "name": f"DEV_{code}"}
        for code in (LCSC, "C2001", "C4001")
    }
    design, rows, report = cs.apply_selection_plan(
        _plan(),
        design=_design(),
        catalog=_catalog(),
        devices=devices,
        ic_ref="U1",
    )
    by_id = {part["id"]: part for part in design["parts"]}
    assert by_id["U1"]["lcsc"] == LCSC
    assert by_id["U1"]["ic"] == f"DEV_{LCSC}"
    assert by_id["U1"]["autoNC"] is True
    assert "symbol" not in by_id["U1"]
    assert "footprint" not in by_id["U1"]
    assert by_id["C1"]["ic"] == "DEV_C2001"
    assert "symbol" not in by_id["C1"]
    assert len(rows) == 3
    assert all(row["lcsc"] for row in rows)
    assert report["mode"] == "production"
    assert report["bom_purchasable"] is True


def test_apply_selection_offline_mode_keeps_inline_parts() -> None:
    design, rows, report = cs.apply_selection_plan(
        _plan(),
        design=_design(),
        catalog=_catalog(),
        devices={},
        ic_ref="U1",
    )
    by_id = {part["id"]: part for part in design["parts"]}
    assert by_id["C1"]["lcsc"] == "C2001"
    assert by_id["C1"]["symbol"] == "CAP"
    assert report["mode"] == "offline"
    assert report["bom_purchasable"] is False
    assert report["missing_official_names"] == ["U1", "C1", "R1"]


def test_write_bom_csv_has_lcsc(tmp_path: Path) -> None:
    _, rows, _ = cs.apply_selection_plan(
        _plan(), design=_design(), catalog=_catalog(), devices={}, ic_ref="U1"
    )
    path = cs.write_bom_csv(tmp_path / "bom.csv", rows)
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = list(csv.DictReader(handle))
    assert len(reader) == 3
    assert {row["lcsc"] for row in reader} == {LCSC, "C2001", "C4001"}
    assert all(row["lcsc"] for row in reader)


def test_validate_applied_design_blocks_geometry_and_bad_lcsc() -> None:
    design = _design()
    for part in design["parts"]:
        part["lcsc"] = {"U1": LCSC, "C1": "C2001", "R1": "C4001"}[part["id"]]
    assert (
        cs.validate_applied_design(
            design, spec=_spec(), ic_ref="U1", catalog=_catalog()
        )
        == []
    )
    design["pcb"] = {}
    design["parts"][1]["lcsc"] = ""
    errors = cs.validate_applied_design(
        design, spec=_spec(), ic_ref="U1", catalog=_catalog()
    )
    assert any("几何字段" in item for item in errors)
    assert any("没有合法 LCSC" in item for item in errors)


def test_make_recipe_has_no_geometry() -> None:
    recipe = cs.make_recipe(_design())
    assert recipe["parts"] == _design()["parts"]
    assert "sch" not in recipe and "pcb" not in recipe and "board" not in recipe
