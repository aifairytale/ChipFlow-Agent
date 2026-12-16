"""节点 2 抽取管线、重试、冲突与 CLI 测试（离线，不调模型）。"""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

import pymupdf
import pytest

from chipflow.workflow import node2_extract as n2
from chipflow.workflow.pdf_prepare import sha256_file

LCSC = "C42376977"


def _make_pdf(path: Path) -> None:
    doc = pymupdf.open()
    page1 = doc.new_page()
    page1.insert_text(
        (72, 72),
        "XXL1509-5.0 150KHz 3A PWM Buck DC/DC Converter. "
        "VIN 4.5V-40V, VOUT 5V, IOUT 3A. Typical application circuit on page 8.",
        fontsize=11,
    )
    # 像素框 [100, 1000, 300, 1200]（150dpi）对应的 PDF 区域，便于核对裁剪结果。
    page1.draw_rect(
        pymupdf.Rect(48, 480, 144, 576), color=(1, 0, 0), fill=(1, 0, 0)
    )
    image_bytes = page1.get_pixmap(dpi=72).tobytes("png")
    page2 = doc.new_page()
    page2.insert_image(pymupdf.Rect(40, 40, 300, 400), stream=image_bytes)
    doc.save(path)
    doc.close()


def valid_spec(lcsc: str = LCSC) -> dict:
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
        "tunable": [],
        "protection": ["过流", "过热"],
        "evidence": {
            "typical_application": {
                "page": 1,
                "bbox": [100, 1000, 300, 1200],
            },
            "package_reference": None,
            "block_diagram": None,
            "pcb_layout_guide": None,
            "recommended_land_pattern": None,
            "images_extracted": True,
            "images_used": True,
            "text_source": "mixed",
            "empty_text_pages": [2],
        },
        "missing": [],
        "conflicts": [],
    }


def local_pins() -> dict:
    names = ["VIN", "OUTPUT", "FB", "EN", "GND"]
    return {
        "pinCount": len(names),
        "pins": [
            {"num": str(index + 1), "name": name}
            for index, name in enumerate(names)
        ],
    }


class FakeRunner:
    def __init__(self, replies: list[str]) -> None:
        self.replies = list(replies)
        self.calls: list[str] = []

    def __call__(self, system_prompt: str, user_prompt: str, work_dir: Path) -> str:
        self.calls.append(user_prompt)
        return self.replies.pop(0)


def make_node1(
    tmp_path: Path,
    *,
    requirement: str = "12V to 5V 2A DCDC",
    sha_override: str | None = None,
) -> Path:
    work = tmp_path / "work"
    target = work / LCSC
    target.mkdir(parents=True)
    pdf = target / "datasheet.pdf"
    _make_pdf(pdf)
    sha = sha_override or sha256_file(pdf)
    (target / "meta.json").write_text(
        json.dumps(
            {
                "lcsc": LCSC,
                "title": "XXL1509-5.0",
                "source_page": "https://example.test/page",
                "pdf_url": "https://example.test/datasheet.pdf",
                "bytes": pdf.stat().st_size,
                "sha256": sha,
                "fetched_at": "2026-12-11T20:00:00+08:00",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (target / "requirement.json").write_text(
        json.dumps(
            {"requirement": requirement, "lcsc": LCSC, "captured_at": "x"},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return work


def state_for(work: Path, tmp_path: Path, requirement: str = "12V to 5V 2A DCDC") -> dict:
    return {
        "lcsc": LCSC,
        "work_dir": str(work),
        "prepare_dir": str(tmp_path / "prepared"),
        "requirement": requirement,
    }


def test_successful_extraction(tmp_path: Path) -> None:
    work = make_node1(tmp_path)
    runner = FakeRunner([json.dumps(valid_spec())])

    result = n2.extract(
        state_for(work, tmp_path),
        runner=runner,
        pin_reader=lambda _lcsc: local_pins(),
    )

    assert result["status"] == "ok"
    assert result["error"] == ""
    assert len(runner.calls) == 1
    assert "text/page-001.txt" in runner.calls[0]
    assert "PDF sha256" in runner.calls[0]

    datasheet = json.loads(
        (work / LCSC / "datasheet.json").read_text(encoding="utf-8")
    )
    report = json.loads(
        (work / LCSC / "extraction_report.json").read_text(encoding="utf-8")
    )
    assert datasheet["part"]["mfr_pn"] == "XXL1509-5.0"
    assert report["attempts"] == 1
    assert report["pin_check"] == "ok"
    assert report["conflicts"] == []
    assert report["text_source"] == "mixed"
    assert report["images_extracted"] is True

    crop_path = Path(report["figure_crops"]["typical_application"])
    assert crop_path.is_file()
    assert crop_path.parent == Path(report["prepare_dir"]) / "figures"
    assert crop_path.name == "typical_application.png"
    pixmap = pymupdf.Pixmap(str(crop_path))
    assert (pixmap.width, pixmap.height) == (200, 200)
    assert pixmap.pixel(100, 100) == (255, 0, 0)
    assert not list(crop_path.parent.glob("package_reference.png"))


def test_retries_once_with_error_list(tmp_path: Path) -> None:
    work = make_node1(tmp_path)
    broken = copy.deepcopy(valid_spec())
    del broken["vin"]
    runner = FakeRunner([json.dumps(broken), json.dumps(valid_spec())])

    result = n2.extract(
        state_for(work, tmp_path),
        runner=runner,
        pin_reader=lambda _lcsc: local_pins(),
    )

    assert result["status"] == "ok"
    assert len(runner.calls) == 2
    assert "上一次输出没有通过校验" in runner.calls[1]
    assert "vin" in runner.calls[1]


def test_fails_after_two_invalid_outputs(tmp_path: Path) -> None:
    work = make_node1(tmp_path)
    broken = copy.deepcopy(valid_spec())
    del broken["vin"]
    runner = FakeRunner([json.dumps(broken), json.dumps(broken)])

    result = n2.extract(
        state_for(work, tmp_path),
        runner=runner,
        pin_reader=lambda _lcsc: local_pins(),
    )

    assert result["status"] == "failed"
    assert result["datasheet_spec"] == {}
    report = json.loads(
        (work / LCSC / "extraction_report.json").read_text(encoding="utf-8")
    )
    assert report["status"] == "failed"
    assert report["attempts"] == 2
    assert any("vin" in error for error in report["errors"])


def test_pin_count_conflict_needs_human(tmp_path: Path) -> None:
    work = make_node1(tmp_path)
    runner = FakeRunner([json.dumps(valid_spec())])

    def only_four_pins(_lcsc: str) -> dict:
        pins = local_pins()
        return {"pinCount": 4, "pins": pins["pins"][:4]}

    result = n2.extract(
        state_for(work, tmp_path),
        runner=runner,
        pin_reader=only_four_pins,
    )

    assert result["status"] == "needs_human"
    report = json.loads(
        (work / LCSC / "extraction_report.json").read_text(encoding="utf-8")
    )
    assert report["pin_check"] == "conflict"
    assert any(c["kind"] == "pin_count" for c in report["conflicts"])
    # 冲突时仍保留 datasheet.json 供人审。
    assert (work / LCSC / "datasheet.json").is_file()


def test_requirement_current_conflict_needs_human(tmp_path: Path) -> None:
    work = make_node1(tmp_path, requirement="12V 转 5V 4A")
    runner = FakeRunner([json.dumps(valid_spec())])

    result = n2.extract(
        state_for(work, tmp_path, requirement="12V 转 5V 4A"),
        runner=runner,
        pin_reader=lambda _lcsc: local_pins(),
    )

    assert result["status"] == "needs_human"
    report = json.loads(
        (work / LCSC / "extraction_report.json").read_text(encoding="utf-8")
    )
    assert any(c["kind"] == "requirement" for c in report["conflicts"])
    assert "4A" in " ".join(c["detail"] for c in report["conflicts"])


def test_requirement_fixed_vout_mismatch_needs_human(tmp_path: Path) -> None:
    work = make_node1(tmp_path, requirement="12V to 3.3V 2A")
    runner = FakeRunner([json.dumps(valid_spec())])

    result = n2.extract(
        state_for(work, tmp_path, requirement="12V to 3.3V 2A"),
        runner=runner,
        pin_reader=lambda _lcsc: local_pins(),
    )

    assert result["status"] == "needs_human"
    report = json.loads(
        (work / LCSC / "extraction_report.json").read_text(encoding="utf-8")
    )
    details = " ".join(c["detail"] for c in report["conflicts"])
    assert any(c["kind"] == "requirement" for c in report["conflicts"])
    assert "3.3V" in details and "5V" in details


def test_not_fixed_output_lists_typical_vouts(tmp_path: Path) -> None:
    work = make_node1(tmp_path, requirement="12V 转 5V 2A")
    spec = copy.deepcopy(valid_spec())
    spec["vout"] = {
        "settable": True,
        "fixed": False,
        "typical_vout": [1.8, 3.3, 5.0],
        "vref": 0.8,
        "vref_unit": "V",
        "formula": "Vout = Vref × (1 + R1/R2)",
        "unit": "V",
    }
    spec["evidence"]["typical_application"] = None
    runner = FakeRunner([json.dumps(spec)])

    result = n2.extract(
        state_for(work, tmp_path, requirement="12V 转 5V 2A"),
        runner=runner,
        pin_reader=lambda _lcsc: local_pins(),
    )

    assert result["status"] == "ok"
    datasheet = json.loads(
        (work / LCSC / "datasheet.json").read_text(encoding="utf-8")
    )
    assert datasheet["vout"]["fixed"] is False
    assert datasheet["vout"]["typical_vout"] == [1.8, 3.3, 5.0]
    report = json.loads(
        (work / LCSC / "extraction_report.json").read_text(encoding="utf-8")
    )
    assert report["figure_crops"] == {}


def test_figure_bbox_out_of_page_bounds_retries_then_fails(tmp_path: Path) -> None:
    work = make_node1(tmp_path)
    broken = copy.deepcopy(valid_spec())
    broken["evidence"]["typical_application"] = {
        "page": 1,
        "bbox": [100, 100, 99999, 200],
    }
    runner = FakeRunner([json.dumps(broken), json.dumps(broken)])

    result = n2.extract(
        state_for(work, tmp_path),
        runner=runner,
        pin_reader=lambda _lcsc: local_pins(),
    )

    assert result["status"] == "failed"
    assert len(runner.calls) == 2
    assert "evidence.typical_application.bbox" in runner.calls[1]
    report = json.loads(
        (work / LCSC / "extraction_report.json").read_text(encoding="utf-8")
    )
    assert report["figure_crops"] == {}
    assert not (work / LCSC / "datasheet.json").exists()


def test_pin_check_unavailable_still_succeeds(tmp_path: Path) -> None:
    work = make_node1(tmp_path)
    runner = FakeRunner([json.dumps(valid_spec())])

    def unavailable(_lcsc: str) -> dict:
        raise n2.PinCheckUnavailable("EasyEDA 客户端未启动")

    result = n2.extract(
        state_for(work, tmp_path), runner=runner, pin_reader=unavailable
    )

    assert result["status"] == "ok"
    report = json.loads(
        (work / LCSC / "extraction_report.json").read_text(encoding="utf-8")
    )
    assert report["pin_check"] == "unavailable"


def test_sha_mismatch_fails_before_agent(tmp_path: Path) -> None:
    work = make_node1(tmp_path, sha_override="0" * 64)
    runner = FakeRunner([json.dumps(valid_spec())])

    result = n2.extract(
        state_for(work, tmp_path),
        runner=runner,
        pin_reader=lambda _lcsc: local_pins(),
    )

    assert result["status"] == "failed"
    assert "sha256" in result["error"]
    assert runner.calls == []
    assert not (work / LCSC / "datasheet.json").exists()


def test_accepts_markdown_fenced_json(tmp_path: Path) -> None:
    work = make_node1(tmp_path)
    fenced = "```json\n" + json.dumps(valid_spec()) + "\n```"
    runner = FakeRunner([fenced])

    result = n2.extract(
        state_for(work, tmp_path),
        runner=runner,
        pin_reader=lambda _lcsc: local_pins(),
    )

    assert result["status"] == "ok"


def test_parse_agent_json_with_surrounding_text() -> None:
    payload = n2.parse_agent_json(
        '这是结果：\n{"part": {"lcsc": "C1"}}\n以上。'
    )
    assert payload["part"]["lcsc"] == "C1"


def test_parse_agent_json_rejects_empty() -> None:
    with pytest.raises(n2.AgentOutputError):
        n2.parse_agent_json("   ")


def test_pin_name_conflict(tmp_path: Path) -> None:
    spec = valid_spec()
    pins = local_pins()
    pins["pins"][2]["name"] = "FEEDBACK"
    conflicts = n2.compare_pins(spec["pins"], pins)
    assert any(item["kind"] == "pin_name" for item in conflicts)


def test_pin_number_conflict() -> None:
    spec = valid_spec()
    pins = local_pins()
    pins["pins"][4]["num"] = "6"
    conflicts = n2.compare_pins(spec["pins"], pins)
    assert any(item["kind"] == "pin_number" for item in conflicts)


@pytest.mark.skipif(shutil.which("node") is None, reason="需要 node")
def test_read_local_pins_parses_eda_output(tmp_path: Path) -> None:
    skill = tmp_path / "skill"
    scripts = skill / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "eda.js").write_text(
        "console.log(JSON.stringify({ok:true,value:{pinCount:2,"
        "pins:[{num:'1',name:'VIN'},{num:'2',name:'GND'}]}}));\n",
        encoding="utf-8",
    )

    pins = n2.read_local_pins("C42376977", skill_dir=skill, retries=0)

    assert pins["pinCount"] == 2
    assert pins["pins"][1]["name"] == "GND"


def test_read_local_pins_missing_script_raises(tmp_path: Path) -> None:
    with pytest.raises(n2.PinCheckUnavailable):
        n2.read_local_pins("C42376977", skill_dir=tmp_path / "nope")


def test_requirement_parsing() -> None:
    assert n2.parse_requirement_values("12V 转 5V 2A") == {
        "vout": 5.0,
        "iout": 2.0,
    }
    assert n2.parse_requirement_values("12V转5V2A") == {
        "vout": 5.0,
        "iout": 2.0,
    }
    assert n2.parse_requirement_values("做一个 DCDC") == {
        "vout": None,
        "iout": None,
    }
