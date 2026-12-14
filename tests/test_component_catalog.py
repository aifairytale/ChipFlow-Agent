"""节点 3 器件标准化：数据归一化 / 过滤 / 降额 / 候选目录测试（离线）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from chipflow.workflow import component_catalog as cc

LCSC = "C1001"


def _row(
    code: str,
    *,
    model: str,
    type_name: str,
    spec: str,
    stock: int = 5000,
    library: str = "expand",
    price: float = 0.01,
    attrs: dict | None = None,
    preferred: bool = False,
    no_buy: str | None = None,
) -> dict:
    return {
        "componentCode": code,
        "componentModelEn": model,
        "componentTypeEn": type_name,
        "firstSortName": type_name,
        "componentName": model,
        "componentSpecificationEn": spec,
        "stockCount": stock,
        "componentLibraryType": library,
        "preferredComponentFlag": preferred,
        "noBuyReason": no_buy,
        "componentPrices": [
            {"startNumber": 1, "endNumber": 999, "productPrice": price},
            {"startNumber": 1000, "endNumber": -1, "productPrice": price / 2},
        ],
        "attributes": [
            {"attribute_name_en": name, "attribute_value_name": value}
            for name, value in (attrs or {}).items()
        ],
    }


class FakeCatalogClient:
    def __init__(self, rows_by_keyword: dict[str, list[dict]]) -> None:
        self.rows_by_keyword = rows_by_keyword
        self.calls: list[tuple[str, str, int]] = []
        self.last_error = ""

    def jlc_search(self, keyword, *, specification="", page_size=50):
        self.calls.append((keyword, specification, page_size))
        return list(self.rows_by_keyword.get(keyword, []))

    def lcsc_detail(self, lcsc):
        return None


def _spec() -> dict:
    return {
        "part": {
            "lcsc": LCSC,
            "mfr_pn": "MP2338",
            "topology": "buck",
            "description": "SOT-583 buck",
        },
        "vin": {"min": 4.5, "max": 28},
        "vout": {"settable": True, "vref": 0.5, "formula": "Vout=0.5*(1+R1/R2)"},
        "iout": {"max": 3},
        "pins": [
            {"num": "1", "name": "VIN", "type": "power", "function": "输入"},
            {"num": "2", "name": "SW", "type": "output", "function": "开关"},
            {"num": "3", "name": "FB", "type": "input", "function": "反馈"},
            {"num": "4", "name": "GND", "type": "ground", "function": "地"},
        ],
        "app_circuit": {"components": [], "description": "buck", "notes": []},
        "missing": [],
        "conflicts": [],
    }


def _design() -> dict:
    return {
        "name": f"{LCSC}-design",
        "parts": [
            {
                "id": "U1",
                "symbol": {"name": "U", "pins": ["1:VIN", "2:SW", "3:FB", "4:GND"]},
                "footprint": {"auto": "SOP", "pins": 8},
                "value": "MP2338",
                "pins": {"1": "VIN", "2": "SW", "3": "FB", "4": "GND"},
            },
            {
                "id": "C1",
                "symbol": "CAP",
                "footprint": "C0603",
                "value": "22uF",
                "pins": {"1": "VIN", "2": "GND"},
            },
            {
                "id": "L1",
                "symbol": "IND",
                "footprint": "L0603",
                "value": "6.8uH",
                "pins": {"1": "SW", "2": "5V"},
            },
            {
                "id": "R1",
                "symbol": "RES",
                "footprint": "R0603",
                "value": "90.9k",
                "pins": {"1": "5V", "2": "FB"},
            },
            {
                "id": "R2",
                "symbol": "RES",
                "footprint": "R0603",
                "value": "10k",
                "pins": {"1": "FB", "2": "GND"},
            },
        ],
        "blocks": [],
        "powers": {"VIN": "up", "GND": "down", "5V": "up"},
        "nets": {},
        "expect": {},
    }


def _rows() -> dict[str, list[dict]]:
    return {
        LCSC: [
            _row(
                LCSC,
                model="MP2338GTL-Z",
                type_name="DC-DC Converters",
                spec="SOT-583",
                stock=2455,
                attrs={"Voltage - Supply": "4.5V~28V", "Output Current": "3A"},
            )
        ],
        "22uF": [
            _row(
                "C2001",
                model="CL10A226MQ8NR",
                type_name="Multilayer Ceramic Capacitors MLCC - SMD/SMT",
                spec="0603",
                attrs={"Capacitance": "22uF", "Voltage Rating": "50V"},
            )
        ],
        "6.8uH": [
            _row(
                "C3001",
                model="SWPA6045S6R8MT",
                type_name="Power Inductors",
                spec="SMD,5.8x5.2mm",
                attrs={
                    "Inductance": "6.8uH",
                    "Current - Saturation(Isat)": "5A",
                },
            )
        ],
        "90.9k": [
            _row(
                "C4001",
                model="0603WAF9092T5E",
                type_name="Chip Resistor - Surface Mount",
                spec="0603",
                attrs={"Resistance": "90.9kΩ", "Power(Watts)": "100mW"},
            )
        ],
        "10k": [
            _row(
                "C4002",
                model="0603WAF1002T5E",
                type_name="Chip Resistor - Surface Mount",
                spec="0603",
                attrs={"Resistance": "10kΩ", "Power(Watts)": "100mW"},
                library="base",
                preferred=True,
            )
        ],
    }


def test_parse_quantity_engineering_notation() -> None:
    assert cc.parse_quantity("90.9k") == pytest.approx(90900)
    assert cc.parse_quantity("4k7") == pytest.approx(4700)
    assert cc.parse_quantity("0R1") == pytest.approx(0.1)
    assert cc.parse_quantity("22uF") == pytest.approx(22e-6)
    assert cc.parse_quantity("0.1uF") == pytest.approx(1e-7)
    assert cc.parse_quantity("6.8uH") == pytest.approx(6.8e-6)
    assert cc.parse_quantity("100mW") == pytest.approx(0.1)
    assert cc.parse_quantity("50V") == pytest.approx(50)


def test_package_normalization() -> None:
    assert cc.package_key("R0603") == "0603"
    assert cc.package_key("C1206") == "1206"
    assert cc.package_key("SMA(DO-214AC)") == "SMA"
    assert cc.package_family("SOT-583") == "sot"
    assert cc.package_family("0603") == "chip"
    assert "1206" in cc.compatible_packages("0603")
    assert "SMA" in cc.compatible_packages("SMA")


def test_net_voltage_map_uses_requirement_nominal() -> None:
    values = cc._net_voltage_map(_design(), _spec(), "12V to 5V 3A")
    assert values["VIN"] == pytest.approx(12)
    assert values["5V"] == pytest.approx(5)
    assert values["FB"] == pytest.approx(0.5)
    assert values["GND"] == pytest.approx(0)


def test_net_voltage_map_derives_comp_and_freq_from_output() -> None:
    design = _design()
    design["parts"].extend(
        [
            {
                "id": "C3",
                "symbol": "CAP",
                "footprint": "C0402",
                "value": "150pF",
                "pins": {"1": "COMP", "2": "COMP_RC"},
            },
            {
                "id": "R3",
                "symbol": "RES",
                "footprint": "R0603",
                "value": "100k",
                "pins": {"1": "COMP_RC", "2": "GND"},
            },
            {
                "id": "R4",
                "symbol": "RES",
                "footprint": "R0603",
                "value": "100k",
                "pins": {"1": "FREQ", "2": "GND"},
            },
        ]
    )
    values = cc._net_voltage_map(design, _spec(), "12V to 5V 3A")
    assert values["COMP"] == pytest.approx(5)
    assert values["COMP_RC"] == pytest.approx(5)
    assert values["FREQ"] == pytest.approx(5)
    # 按 5V 输出做保守降额：8V 电容不够 2×，50V 通过。
    cap = design["parts"][-3]
    assert (
        cc.check_derating(
            cap,
            {"attributes": {"Voltage Rating": "8V"}},
            kind="capacitor",
            net_voltages=values,
            spec=_spec(),
        ).status
        == "fail"
    )
    assert (
        cc.check_derating(
            cap,
            {"attributes": {"Voltage Rating": "50V"}},
            kind="capacitor",
            net_voltages=values,
            spec=_spec(),
        ).status
        == "pass"
    )


def test_derating_capacitor_pass_fail_unknown() -> None:
    nets = cc._net_voltage_map(_design(), _spec(), "12V to 5V 3A")
    part = {"id": "C1", "value": "22uF", "pins": {"1": "VIN", "2": "GND"}}
    assert (
        cc.check_derating(
            part,
            {"attributes": {"Voltage Rating": "50V"}},
            kind="capacitor",
            net_voltages=nets,
            spec=_spec(),
        ).status
        == "pass"
    )
    assert (
        cc.check_derating(
            part,
            {"attributes": {"Voltage Rating": "10V"}},
            kind="capacitor",
            net_voltages=nets,
            spec=_spec(),
        ).status
        == "fail"
    )
    assert (
        cc.check_derating(
            part,
            {"attributes": {}},
            kind="capacitor",
            net_voltages=nets,
            spec=_spec(),
        ).status
        == "unknown"
    )


def test_derating_inductor_requires_saturation_current() -> None:
    nets = cc._net_voltage_map(_design(), _spec(), "12V to 5V 3A")
    part = {"id": "L1", "value": "6.8uH", "pins": {"1": "SW", "2": "5V"}}
    assert (
        cc.check_derating(
            part,
            {"attributes": {"Current - Saturation(Isat)": "5A"}},
            kind="inductor",
            net_voltages=nets,
            spec=_spec(),
        ).status
        == "pass"
    )
    assert (
        cc.check_derating(
            part,
            {"attributes": {"Current - Saturation(Isat)": "1A"}},
            kind="inductor",
            net_voltages=nets,
            spec=_spec(),
        ).status
        == "fail"
    )
    assert (
        cc.check_derating(
            part,
            {"attributes": {}},
            kind="inductor",
            net_voltages=nets,
            spec=_spec(),
        ).status
        == "unknown"
    )


def test_build_catalog_finds_candidates_and_records_package_change(tmp_path: Path) -> None:
    client = FakeCatalogClient(_rows())
    destination = tmp_path / "component_catalog.json"
    catalog = cc.build_component_catalog(
        _design(),
        _spec(),
        "12V to 5V 3A",
        destination,
        ic_ref="U1",
        client=client,
        options=cc.CatalogOptions(cache_dir=None),
    )
    assert destination.is_file()
    assert catalog["unresolved"] == []
    by_id = {part["part_id"]: part for part in catalog["parts"]}
    assert by_id["U1"]["candidates"][0]["lcsc"] == LCSC
    assert by_id["U1"]["locked"] is True
    assert by_id["C1"]["candidates"][0]["lcsc"] == "C2001"
    assert by_id["L1"]["candidates"][0]["package_change"] == {
        "from": "0603",
        "to": "SMD,5.8X5.2MM",
    }
    assert by_id["R2"]["candidates"][0]["component_library_type"] == "base"
    assert all(part["candidates"] for part in catalog["parts"])


def test_build_catalog_rejects_out_of_stock_and_non_smt(tmp_path: Path) -> None:
    rows = {
        LCSC: [_row(LCSC, model="U", type_name="DC-DC Converters", spec="SOT-583")],
        "22uF": [
            _row(
                "C2002",
                model="CAP",
                type_name="Multilayer Ceramic Capacitors MLCC - SMD/SMT",
                spec="0603",
                stock=1,
                attrs={"Capacitance": "22uF", "Voltage Rating": "50V"},
            )
        ],
        "6.8uH": [
            _row(
                "C3002",
                model="IND",
                type_name="Power Inductors",
                spec="SMD,5.8x5.2mm",
                attrs={"Inductance": "6.8uH", "Current - Saturation(Isat)": "5A"},
            )
        ],
        "90.9k": [
            _row(
                "C4003",
                model="RES",
                type_name="Chip Resistor - Surface Mount",
                spec="0603",
                attrs={"Resistance": "90.9kΩ", "Power(Watts)": "100mW"},
            )
        ],
        "10k": [
            _row(
                "C4004",
                model="RES",
                type_name="Chip Resistor - Surface Mount",
                spec="0603",
                no_buy="停贴",
                attrs={"Resistance": "10kΩ", "Power(Watts)": "100mW"},
            )
        ],
    }
    catalog = cc.build_component_catalog(
        _design(),
        _spec(),
        "12V to 5V 3A",
        tmp_path / "catalog.json",
        ic_ref="U1",
        client=FakeCatalogClient(rows),
        options=cc.CatalogOptions(cache_dir=None),
    )
    unresolved = {item["part_id"] for item in catalog["unresolved"]}
    assert "C1" in unresolved
    assert "R2" in unresolved
    assert catalog["parts"][1]["reject_reasons"]


def test_build_catalog_default_min_stock_two_keeps_other_candidate(tmp_path: Path) -> None:
    assert cc.DEFAULT_MIN_STOCK == 2
    rows = _rows()
    rows["22uF"] = [
        _row(
            "C2000",
            model="CAP_LOW",
            type_name="Multilayer Ceramic Capacitors MLCC - SMD/SMT",
            spec="0603",
            stock=1,
            attrs={"Capacitance": "22uF", "Voltage Rating": "50V"},
        ),
        _row(
            "C2001",
            model="CL10A226MQ8NR",
            type_name="Multilayer Ceramic Capacitors MLCC - SMD/SMT",
            spec="0603",
            stock=2,
            attrs={"Capacitance": "22uF", "Voltage Rating": "50V"},
        ),
    ]
    catalog = cc.build_component_catalog(
        _design(),
        _spec(),
        "12V to 5V 3A",
        tmp_path / "catalog.json",
        ic_ref="U1",
        client=FakeCatalogClient(rows),
        options=cc.CatalogOptions(cache_dir=None),
    )
    assert catalog["rules"]["min_stock"] == 2
    c1 = next(part for part in catalog["parts"] if part["part_id"] == "C1")
    assert [candidate["lcsc"] for candidate in c1["candidates"]] == ["C2001"]
    assert any("库存 1 < 2" in reason for reason in c1["reject_reasons"])


def test_build_catalog_rejects_missing_main_ic_stock(tmp_path: Path) -> None:
    rows = {
        LCSC: [
            _row(
                LCSC,
                model="U",
                type_name="DC-DC Converters",
                spec="SOT-583",
                stock=0,
            )
        ]
    }
    catalog = cc.build_component_catalog(
        _design(),
        _spec(),
        "12V to 5V",
        tmp_path / "catalog.json",
        ic_ref="U1",
        client=FakeCatalogClient(rows),
        options=cc.CatalogOptions(cache_dir=None),
    )
    assert any(item["part_id"] == "U1" for item in catalog["unresolved"])


def test_build_catalog_rejects_geometry_in_design(tmp_path: Path) -> None:
    design = _design()
    design["sch"] = {}
    with pytest.raises(cc.CatalogError):
        cc.build_component_catalog(
            design,
            _spec(),
            "12V to 5V",
            tmp_path / "catalog.json",
            ic_ref="U1",
            client=FakeCatalogClient(_rows()),
            options=cc.CatalogOptions(cache_dir=None),
        )
