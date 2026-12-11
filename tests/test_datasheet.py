"""节点 1 的离线测试：LCSC 解析、PDF 链接选择、下载缓存与重试。

不联网：所有 HTTP 都通过 `opener` 注入；`sleep_seconds=0` 避免测试变慢。
"""

from __future__ import annotations

import hashlib
import json
import urllib.error
from pathlib import Path

import pytest

from chipflow.workflow import datasheet as ds

LCSC = "C42376977"
TITLE = "XXL1509-5.0"
PRODUCT_ID = 44273613
API_URL = ds.EASYEDA_PRODUCT_API.format(lcsc=LCSC)
PAGE_URL = ds.datasheet_page_url(TITLE, PRODUCT_ID)
PDF_URL = "https://atta.szlcsc.com/upload/public/pdf/source/20241105/ABC.pdf"


def _product_json() -> bytes:
    return json.dumps(
        {
            "success": True,
            "result": {"title": TITLE, "lcsc": {"id": PRODUCT_ID, "number": LCSC}},
        }
    ).encode("utf-8")


def _page_html(*pdf_urls: str) -> bytes:
    links = "".join(f'<a href="{url}#page=1&amp;view=fitH">pdf</a>' for url in pdf_urls)
    return f"<html><body>{links}</body></html>".encode("utf-8")


class FakeOpener:
    """按 URL 返回预设内容，并记录调用顺序。"""

    def __init__(self, responses: dict[str, object]):
        self.responses = responses
        self.calls: list[str] = []

    def __call__(self, url: str, *, referer=None, timeout=None) -> bytes:
        self.calls.append(url)
        value = self.responses[url]
        if isinstance(value, Exception):
            raise value
        if callable(value):
            return value()
        return value  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# LCSC 编号
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("C42376977", "C42376977"),
        ("c7950", "C7950"),
        ("42376977", "C42376977"),
        ("芯片用 C42376977，12V 转 5V 2A", "C42376977"),
        ("12V 转 5V", None),
        ("", None),
        (None, None),
    ],
)
def test_normalize_lcsc(raw, expected) -> None:
    assert ds.normalize_lcsc(raw) == expected


def test_extract_lcsc_from_requirement_text() -> None:
    text = "做一个 12V 转 5V 2A 的 DCDC，主芯片用 C42376977。"
    assert ds.extract_lcsc(text) == "C42376977"


# ---------------------------------------------------------------------------
# PDF 链接选择
# ---------------------------------------------------------------------------
def test_find_pdf_url_prefers_lcsc_hosted_manual() -> None:
    html = _page_html(
        "https://www.onsemi.cn/download/application-notes/pdf/and8169-d.pdf",
        PDF_URL,
    )
    assert ds.find_pdf_url(html, PAGE_URL) == PDF_URL


def test_find_pdf_url_ignores_rohs_only() -> None:
    html = _page_html("https://example.com/C42376977-rohs-declaration.pdf")
    with pytest.raises(ds.NoPdfError):
        ds.find_pdf_url(html, PAGE_URL)


def test_find_pdf_url_falls_back_to_plain_pdf() -> None:
    plain = "https://example.com/manufacturer-datasheet.pdf"
    assert ds.find_pdf_url(_page_html(plain), PAGE_URL) == plain


# ---------------------------------------------------------------------------
# 下载
# ---------------------------------------------------------------------------
def _pdf_bytes() -> bytes:
    return b"%PDF-1.7\n" + b"x" * 2048


def _ok_opener() -> FakeOpener:
    return FakeOpener(
        {
            API_URL: _product_json(),
            PAGE_URL: _page_html(PDF_URL),
            PDF_URL: _pdf_bytes(),
        }
    )


def test_download_writes_pdf_and_meta(tmp_path: Path) -> None:
    opener = _ok_opener()
    result = ds.download_datasheet(LCSC, tmp_path, opener=opener, sleep_seconds=0)

    assert result.cached is False
    assert result.lcsc == LCSC
    pdf_path = Path(result.path)
    assert pdf_path.read_bytes() == _pdf_bytes()
    assert result.sha256 == hashlib.sha256(_pdf_bytes()).hexdigest()
    assert result.bytes == len(_pdf_bytes())
    assert result.source_page == PAGE_URL
    assert result.pdf_url == PDF_URL

    meta = json.loads((pdf_path.parent / "meta.json").read_text(encoding="utf-8"))
    assert meta["lcsc"] == LCSC
    assert meta["sha256"] == result.sha256
    assert opener.calls == [API_URL, PAGE_URL, PDF_URL]


def test_download_reuses_cache_without_network(tmp_path: Path) -> None:
    first = ds.download_datasheet(LCSC, tmp_path, opener=_ok_opener(), sleep_seconds=0)

    def _boom(*args, **kwargs):
        raise AssertionError("命中缓存时不应联网")

    second = ds.download_datasheet(
        LCSC, tmp_path, opener=_boom, sleep_seconds=0
    )
    assert second.cached is True
    assert second.sha256 == first.sha256
    assert second.path == first.path


def test_download_retries_network_once(tmp_path: Path) -> None:
    attempts = {"pdf": 0}

    def pdf_response() -> bytes:
        attempts["pdf"] += 1
        if attempts["pdf"] == 1:
            raise urllib.error.URLError("connection reset")
        return _pdf_bytes()

    opener = FakeOpener(
        {
            API_URL: _product_json(),
            PAGE_URL: _page_html(PDF_URL),
            PDF_URL: pdf_response,
        }
    )
    result = ds.download_datasheet(
        LCSC, tmp_path, opener=opener, retries=1, sleep_seconds=0
    )
    assert result.bytes == len(_pdf_bytes())
    assert attempts["pdf"] == 2


def test_download_does_not_retry_http_404(tmp_path: Path) -> None:
    def page_404():
        raise urllib.error.HTTPError(PAGE_URL, 404, "Not Found", {}, None)

    opener = FakeOpener({API_URL: _product_json(), PAGE_URL: page_404})
    with pytest.raises(ds.NetworkError):
        ds.download_datasheet(LCSC, tmp_path, opener=opener, sleep_seconds=0)
    # 一次失败即退出，没有第二次请求页面。
    assert opener.calls.count(PAGE_URL) == 1


def test_download_no_pdf_on_page_does_not_fetch_pdf(tmp_path: Path) -> None:
    opener = FakeOpener(
        {API_URL: _product_json(), PAGE_URL: _page_html()}
    )
    with pytest.raises(ds.NoPdfError):
        ds.download_datasheet(LCSC, tmp_path, opener=opener, sleep_seconds=0)
    assert opener.calls == [API_URL, PAGE_URL]


def test_download_invalid_pdf_raises(tmp_path: Path) -> None:
    opener = FakeOpener(
        {
            API_URL: _product_json(),
            PAGE_URL: _page_html(PDF_URL),
            PDF_URL: b"<html>not a pdf</html>",
        }
    )
    with pytest.raises(ds.NoPdfError):
        ds.download_datasheet(LCSC, tmp_path, opener=opener, sleep_seconds=0)
    # 失败时不应留下正式 PDF 文件。
    assert not (tmp_path / LCSC / "datasheet.pdf").exists()


def test_product_not_found_raises(tmp_path: Path) -> None:
    opener = FakeOpener({API_URL: b'{"success": false, "result": null}'})
    with pytest.raises(ds.DeviceNotFoundError):
        ds.download_datasheet(LCSC, tmp_path, opener=opener, sleep_seconds=0)


def test_datasheet_page_url_quotes_title() -> None:
    url = ds.datasheet_page_url("LM358 (Dual)", 8427)
    assert url == "https://item.szlcsc.com/datasheet/LM358%20%28Dual%29/8427.html"
