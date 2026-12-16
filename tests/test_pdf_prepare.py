"""节点 2 PDF 预处理测试（离线，合成 PDF）。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pymupdf
import pytest

from chipflow.workflow.pdf_prepare import (
    PdfPrepareError,
    prepare_pdf,
    sha256_file,
)


def _make_pdf(path: Path) -> None:
    """2 页合成 PDF：第 1 页有文本，第 2 页只有一张位图（模拟整页图）。"""
    doc = pymupdf.open()
    page1 = doc.new_page()
    page1.insert_text(
        (72, 72),
        "XXL1509-5.0 150KHz 3A PWM Buck DC/DC Converter. "
        "VIN 4.5V-40V, VOUT 5V, IOUT 3A. See typical application circuit.",
        fontsize=11,
    )
    image_bytes = page1.get_pixmap(dpi=72).tobytes("png")
    page2 = doc.new_page()
    page2.insert_image(pymupdf.Rect(40, 40, 300, 400), stream=image_bytes)
    doc.save(path)
    doc.close()


def test_prepare_pdf_writes_text_pages_and_manifest(tmp_path: Path) -> None:
    pdf = tmp_path / "datasheet.pdf"
    _make_pdf(pdf)
    out = tmp_path / "prepared"

    manifest = prepare_pdf(pdf, out)

    assert manifest["pages"] == 2
    assert manifest["empty_text_pages"] == [2]
    assert manifest["rendered_pages"] == [1, 2]
    assert manifest["images_extracted"] is True
    assert manifest["image_count"] >= 1
    assert manifest["sha256"] == sha256_file(pdf)
    assert manifest["page_list"][0]["width"] > 0
    assert manifest["page_list"][0]["height"] > 0
    rendered = manifest["page_list"][0]
    assert (rendered["width"], rendered["height"]) == (
        pymupdf.Pixmap(str(out / "pages" / "page-001.png")).width,
        pymupdf.Pixmap(str(out / "pages" / "page-001.png")).height,
    )

    assert (out / "manifest.json").is_file()
    assert (out / "text" / "page-001.txt").read_text(encoding="utf-8").strip()
    assert (out / "text" / "page-002.txt").read_text(encoding="utf-8").strip() == ""
    assert (out / "pages" / "page-001.png").is_file()
    assert (out / "pages" / "page-002.png").is_file()
    assert list((out / "images").glob("page-002-img-*.png"))

    on_disk = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert on_disk["pages"] == manifest["pages"]


def test_prepare_pdf_rejects_non_pdf(tmp_path: Path) -> None:
    fake = tmp_path / "not.pdf"
    fake.write_bytes(b"not a pdf")
    with pytest.raises(PdfPrepareError):
        prepare_pdf(fake, tmp_path / "prepared")


def test_prepare_pdf_rejects_missing_file(tmp_path: Path) -> None:
    with pytest.raises(PdfPrepareError):
        prepare_pdf(tmp_path / "missing.pdf", tmp_path / "prepared")


def test_sha256_file_matches_hashlib(tmp_path: Path) -> None:
    target = tmp_path / "x.bin"
    target.write_bytes(b"chipflow")
    assert sha256_file(target) == hashlib.sha256(b"chipflow").hexdigest()
