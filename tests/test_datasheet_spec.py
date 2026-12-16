"""节点 2 结构化 schema 与验收规则测试（离线）。"""

from __future__ import annotations

import copy

from chipflow.workflow.datasheet_spec import validate_spec


def valid_spec(lcsc: str = "C42376977") -> dict:
    return {
        "part": {
            "lcsc": lcsc,
            "mfr_pn": "XXL1509-5.0",
            "manufacturer": "XBLW(芯伯乐)",
            "topology": "buck",
            "description": "4.5-40V 输入，5V/3A 输出，SOIC-8",
        },
        "vin": {"min": 4.5, "max": 40, "unit": "V"},
        "vout": {
            "settable": False,
            "fixed": True,
            "typical_vout": [5.0],
            "vref": None,
            "vref_unit": "V",
            "formula": None,
            "unit": "V",
        },
        "iout": {"max": 3.0, "unit": "A"},
        "fsw": {"typ": 150.0, "unit": "kHz", "adjustable": False},
        "pins": [
            {"num": "1", "name": "VIN", "type": "power", "function": "输入电源"},
            {"num": "2", "name": "OUTPUT", "type": "output", "function": "开关输出"},
            {"num": "3", "name": "FB", "type": "input", "function": "反馈"},
            {"num": "4", "name": "EN", "type": "input", "function": "使能"},
            {"num": "5", "name": "GND", "type": "ground", "function": "地"},
        ],
        "app_circuit": {
            "components": [
                {
                    "ref": "L1",
                    "kind": "inductor",
                    "value": "10uH",
                    "connects": ["SW", "5V"],
                }
            ],
            "description": "典型应用：输入电容、功率电感、输出电容与反馈分压。",
            "notes": ["输入电容靠近 VIN"],
        },
        "layout_hints": ["FB 远离 SW"],
        "tunable": [
            {
                "ref": "R1",
                "affects": "vout",
                "range": ["10k", "100k"],
                "formula": "Vout = Vref × (1 + R1/R2)",
            }
        ],
        "protection": ["过流", "过热"],
        "evidence": {
            "typical_application": {"page": 1, "bbox": [100, 100, 400, 300]},
            "package_reference": {"page": 2, "bbox": [100, 100, 400, 300]},
            "block_diagram": None,
            "pcb_layout_guide": None,
            "recommended_land_pattern": None,
            "images_extracted": True,
            "images_used": True,
            "text_source": "text",
            "empty_text_pages": [],
        },
        "missing": [],
        "conflicts": [],
    }


def test_valid_spec_passes() -> None:
    assert validate_spec(valid_spec(), lcsc="C42376977", page_count=11) == []


def test_missing_required_section_fails() -> None:
    spec = valid_spec()
    del spec["vin"]
    errors = validate_spec(spec, lcsc="C42376977", page_count=11)
    assert any("vin" in error for error in errors)


def test_vin_order_fails() -> None:
    spec = valid_spec()
    spec["vin"] = {"min": 40, "max": 4.5, "unit": "V"}
    errors = validate_spec(spec, lcsc="C42376977", page_count=11)
    assert any("min" in error and "小于" in error for error in errors)


def test_vin_non_positive_fails() -> None:
    spec = valid_spec()
    spec["vin"] = {"min": 0, "max": 40, "unit": "V"}
    errors = validate_spec(spec, lcsc="C42376977", page_count=11)
    assert any("正数" in error for error in errors)


def test_duplicate_pin_numbers_fail() -> None:
    spec = valid_spec()
    spec["pins"][1]["num"] = "1"
    errors = validate_spec(spec, lcsc="C42376977", page_count=11)
    assert any("pins.num" in error and "重复" in error for error in errors)


def test_settable_without_formula_fails() -> None:
    spec = valid_spec()
    spec["vout"] = {
        "settable": True,
        "fixed": False,
        "typical_vout": [1.8, 3.3, 5.0],
        "vref": 0.8,
        "vref_unit": "V",
        "formula": None,
        "unit": "V",
    }
    errors = validate_spec(spec, lcsc="C42376977", page_count=11)
    assert any("formula" in error for error in errors)


def test_not_fixed_requires_typical_vout_array() -> None:
    spec = valid_spec()
    spec["vout"].update({"settable": True, "fixed": False, "typical_vout": []})
    spec["vout"].update({"vref": 0.8, "formula": "Vout = Vref × (1 + R1/R2)"})
    errors = validate_spec(spec, lcsc="C42376977", page_count=11)
    assert any("typical_vout" in error for error in errors)


def test_not_fixed_with_typical_vout_passes() -> None:
    spec = valid_spec()
    spec["vout"].update(
        {
            "settable": True,
            "fixed": False,
            "typical_vout": [1.8, 3.3, 5.0],
            "vref": 0.8,
            "formula": "Vout = Vref × (1 + R1/R2)",
        }
    )
    assert validate_spec(spec, lcsc="C42376977", page_count=11) == []


def test_typical_vout_non_positive_fails() -> None:
    spec = valid_spec()
    spec["vout"]["typical_vout"] = [5.0, 0]
    errors = validate_spec(spec, lcsc="C42376977", page_count=11)
    assert any("typical_vout" in error and "正数" in error for error in errors)


def test_lcsc_mismatch_fails() -> None:
    errors = validate_spec(
        valid_spec("C7950"), lcsc="C42376977", page_count=11
    )
    assert any("part.lcsc" in error for error in errors)


def test_evidence_figure_page_out_of_range_fails() -> None:
    spec = valid_spec()
    spec["evidence"]["typical_application"] = {
        "page": 99,
        "bbox": [0, 0, 10, 10],
    }
    errors = validate_spec(spec, lcsc="C42376977", page_count=11)
    assert any("越界" in error for error in errors)


def test_evidence_pages_field_removed() -> None:
    spec = valid_spec()
    spec["evidence"]["pages"] = [1]
    errors = validate_spec(spec, lcsc="C42376977", page_count=11)
    assert any("pages" in error for error in errors)


def test_evidence_figure_bbox_invalid_fails() -> None:
    spec = valid_spec()
    spec["evidence"]["typical_application"] = {
        "page": 1,
        "bbox": [100, 100, 50, 300],
    }
    errors = validate_spec(spec, lcsc="C42376977", page_count=11)
    assert any("bbox" in error for error in errors)

    spec = valid_spec()
    spec["evidence"]["typical_application"] = {
        "page": 1,
        "bbox": [100, 100, 300],
    }
    errors = validate_spec(spec, lcsc="C42376977", page_count=11)
    assert any("bbox" in error for error in errors)


def test_evidence_figure_bbox_out_of_page_pixels_fails() -> None:
    spec = valid_spec()
    errors = validate_spec(
        spec,
        lcsc="C42376977",
        page_count=11,
        page_sizes={1: (500, 500), 2: (500, 500)},
    )
    assert errors == []
    spec["evidence"]["typical_application"] = {
        "page": 1,
        "bbox": [100, 100, 600, 300],
    }
    errors = validate_spec(
        spec,
        lcsc="C42376977",
        page_count=11,
        page_sizes={1: (500, 500), 2: (500, 500)},
    )
    assert any("超出" in error and "500x500" in error for error in errors)


def test_evidence_figures_can_be_null() -> None:
    spec = valid_spec()
    for field in (
        "typical_application",
        "package_reference",
        "block_diagram",
        "pcb_layout_guide",
        "recommended_land_pattern",
    ):
        spec["evidence"][field] = None
    assert validate_spec(spec, lcsc="C42376977", page_count=11) == []


def test_app_circuit_needs_components_or_description() -> None:
    spec = copy.deepcopy(valid_spec())
    spec["app_circuit"] = {"components": [], "description": "", "notes": []}
    errors = validate_spec(spec, lcsc="C42376977", page_count=11)
    assert any("app_circuit" in error for error in errors)


def test_extra_field_rejected() -> None:
    spec = valid_spec()
    spec["part"]["unexpected"] = "x"
    errors = validate_spec(spec, lcsc="C42376977", page_count=11)
    assert any("unexpected" in error for error in errors)


def test_null_optional_lists_are_normalized() -> None:
    """模型常用 null 表示“未给出”，数组字段不应因此让整份结果失败。"""
    spec = valid_spec()
    spec["app_circuit"]["components"][0]["connects"] = None
    spec["app_circuit"]["notes"] = None
    spec["layout_hints"] = None
    spec["tunable"][0]["range"] = None
    spec["protection"] = None
    spec["vout"]["typical_vout"] = None
    spec["evidence"]["empty_text_pages"] = None
    assert validate_spec(spec, lcsc="C42376977", page_count=11) == []
