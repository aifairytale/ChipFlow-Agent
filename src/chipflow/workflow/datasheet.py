"""LCSC 编号 → 数据手册 PDF。

节点 1 的下载实现（纯脚本，不启 agent）：

    1. 查 EasyEDA 公开器件接口，拿到器件标题与 LCSC 商品 id；
    2. 拼出 LCSC 数据手册页（item.szlcsc.com/datasheet/<title>/<id>.html）；
    3. 从页面里找出真正的 PDF 链接（优先嘉立创托管的 atta.szlcsc.com）；
    4. 下载并用 `%PDF-` 魔数校验，按 sha256 缓存到本地。

约定：
    - 网络类错误（超时 / 连接失败 / 5xx / 429）重试 1 次；
    - “页面没有 PDF”“下载到的不是 PDF”不重试，直接报错；
    - 已缓存且 sha256 一致的 PDF 不再联网。
"""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

# EasyEDA 公开器件接口（网页版同款，不需要启动 EDA 客户端）。
EASYEDA_PRODUCT_API = (
    "https://easyeda.com/api/products/{lcsc}/components?version=6.5.40"
)
# LCSC 数据手册页；title 与 product id 来自上面的接口。
LCSC_DATASHEET_PAGE = "https://item.szlcsc.com/datasheet/{title}/{product_id}.html"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36 ChipFlow/0.1"
)
# LCSC 编号：C + 4~10 位数字（C7950、C42376977 都合法）。
LCSC_RE = re.compile(r"\bC\d{4,10}\b", re.IGNORECASE)
# 页面里的 PDF 链接；允许带 query，但不吃引号/空白/反斜杠。
PDF_URL_RE = re.compile(
    r"""https?://[^"'\s\\]+?\.pdf(?:\?[^"'\s\\]*)?""", re.IGNORECASE
)
# RoHS / REACH / 认证类文件不是数据手册，不能当手册下载。
NON_MANUAL_HINTS = (
    "rohs",
    "reach",
    "certificat",
    "declaration",
    "msds",
    "material-declaration",
    "test-report",
)

DEFAULT_TIMEOUT_SECONDS = 25.0
DEFAULT_RETRIES = 1


class DatasheetError(RuntimeError):
    """节点 1 的可读错误基类（CLI 只打印消息，不打印堆栈）。"""


class MissingLcscError(DatasheetError):
    """需求里没有可识别的 LCSC 编号。"""


class DeviceNotFoundError(DatasheetError):
    """EasyEDA / LCSC 查无此器件。"""


class NoPdfError(DatasheetError):
    """页面能打开，但没有可用的数据手册 PDF。"""


class NetworkError(DatasheetError):
    """网络层失败（重试后仍失败）。"""


@dataclass(frozen=True)
class Datasheet:
    """一次成功下载的结果；只把路径与哈希放进 LangGraph state。"""

    lcsc: str
    path: str
    sha256: str
    bytes: int
    source_page: str
    pdf_url: str
    fetched_at: str
    cached: bool = False

    def as_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# 1) 需求文本 → LCSC 编号
# ---------------------------------------------------------------------------
def normalize_lcsc(value: str | None) -> str | None:
    """从单个输入里提取并规范化 LCSC 编号；找不到返回 None。"""
    if not value:
        return None
    text = str(value).strip()
    match = LCSC_RE.search(text)
    if match:
        return match.group(0).upper()
    # 容忍用户只写数字（42376977 → C42376977）。
    digits = re.fullmatch(r"(\d{4,10})", text)
    if digits:
        return "C" + digits.group(1)
    return None


def extract_lcsc(text: str | None) -> str | None:
    """从需求描述里找第一个 LCSC 编号。"""
    return normalize_lcsc(text)


# ---------------------------------------------------------------------------
# 2) HTTP：网络错误重试一次
# ---------------------------------------------------------------------------
Opener = Callable[..., bytes]


def _http_get(
    url: str,
    *,
    referer: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    retries: int = DEFAULT_RETRIES,
    opener: Opener | None = None,
    sleep_seconds: float = 1.5,
) -> bytes:
    """GET 一个 URL 并返回 body。

    `opener` 是测试注入点；默认用 urllib。只对网络层错误重试，HTTP 4xx 直接失败。
    """
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "*/*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    if referer:
        headers["Referer"] = referer

    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            if opener is not None:
                return opener(url, referer=referer, timeout=timeout)
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            # 429 / 5xx 属于可重试的网络/服务端抖动；其余 4xx 不重试。
            if exc.code in (429, 500, 502, 503, 504) and attempt < retries:
                last_error = exc
                time.sleep(sleep_seconds)
                continue
            raise NetworkError(f"HTTP {exc.code}：{url}") from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError) as exc:
            if attempt < retries:
                last_error = exc
                time.sleep(sleep_seconds)
                continue
            reason = getattr(exc, "reason", exc)
            raise NetworkError(f"网络错误：{reason}（{url}）") from exc

    raise NetworkError(f"网络错误：{last_error}（{url}）")


# ---------------------------------------------------------------------------
# 3) 找数据手册 PDF
# ---------------------------------------------------------------------------
def _product_info(payload: bytes, lcsc: str) -> tuple[str, int]:
    """解析 EasyEDA 接口返回，拿到 (title, lcsc product id)。"""
    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DeviceNotFoundError(f"器件接口返回的不是 JSON：{lcsc}") from exc

    result = data.get("result") if isinstance(data, dict) else None
    if not data.get("success") or not isinstance(result, dict):
        raise DeviceNotFoundError(f"库里查不到器件 {lcsc}")

    title = str(result.get("title") or "").strip()
    lcsc_info = result.get("lcsc") or {}
    product_id = lcsc_info.get("id")
    if not title or not product_id:
        raise DeviceNotFoundError(f"器件 {lcsc} 缺少标题或商品 id，无法定位数据手册")
    return title, int(product_id)


def datasheet_page_url(title: str, product_id: int) -> str:
    """按 LCSC 的页面规则拼出数据手册页。"""
    return LCSC_DATASHEET_PAGE.format(
        title=urllib.parse.quote(title, safe=""),
        product_id=product_id,
    )


def find_pdf_url(page_html: bytes | str, page_url: str = "") -> str:
    """从 LCSC 数据手册页里挑出主手册 PDF 链接。

    页面里可能同时有主手册、应用笔记、RoHS 声明；优先嘉立创托管的
    `atta.szlcsc.com/upload/public/pdf/source/`，并排除认证类文件。
    """
    if isinstance(page_html, bytes):
        page_html = page_html.decode("utf-8", errors="replace")
    text = html_lib.unescape(page_html)
    candidates: list[str] = []
    for match in PDF_URL_RE.findall(text):
        url = match.split("#", 1)[0]
        if url and url not in candidates:
            candidates.append(url)

    def score(url: str) -> int:
        lowered = url.lower()
        parsed = urllib.parse.urlparse(url)
        value = 0
        if parsed.netloc.endswith("atta.szlcsc.com"):
            value += 50
            if "/pdf/source/" in parsed.path.lower():
                value += 50
        if any(hint in lowered for hint in NON_MANUAL_HINTS):
            value -= 200
        return value

    ranked = sorted(candidates, key=score, reverse=True)
    if ranked and score(ranked[0]) > 0:
        return ranked[0]
    if ranked and score(ranked[0]) == 0:
        # 没有嘉立创托管文件时，退而取页面里第一个普通 PDF（通常是厂商手册）。
        return ranked[0]
    raise NoPdfError(f"数据手册页里没有可用的 PDF：{page_url}")


# ---------------------------------------------------------------------------
# 4) 下载 + 缓存
# ---------------------------------------------------------------------------
def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _load_cached(pdf_path: Path, meta_path: Path, lcsc: str) -> Datasheet | None:
    if not pdf_path.is_file() or not meta_path.is_file():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if meta.get("lcsc") != lcsc:
        return None
    if pdf_path.stat().st_size != meta.get("bytes"):
        return None
    with pdf_path.open("rb") as handle:
        if handle.read(5) != b"%PDF-":
            return None
    if _sha256(pdf_path) != meta.get("sha256"):
        return None
    return Datasheet(
        lcsc=lcsc,
        path=str(pdf_path),
        sha256=meta["sha256"],
        bytes=int(meta["bytes"]),
        source_page=meta.get("source_page", ""),
        pdf_url=meta.get("pdf_url", ""),
        fetched_at=meta.get("fetched_at", ""),
        cached=True,
    )


def download_datasheet(
    lcsc: str,
    out_dir: str | Path,
    *,
    opener: Opener | None = None,
    retries: int = DEFAULT_RETRIES,
    sleep_seconds: float = 1.5,
) -> Datasheet:
    """下载 `lcsc` 的数据手册到 `<out_dir>/<lcsc>/datasheet.pdf`。

    已有缓存且 sha256 一致时直接复用，不联网。
    """
    normalized = normalize_lcsc(lcsc)
    if normalized is None:
        raise MissingLcscError(f"不是合法的 LCSC 编号：{lcsc!r}")

    target_dir = Path(out_dir) / normalized
    pdf_path = target_dir / "datasheet.pdf"
    meta_path = target_dir / "meta.json"

    cached = _load_cached(pdf_path, meta_path, normalized)
    if cached is not None:
        return cached

    payload = _http_get(
        EASYEDA_PRODUCT_API.format(lcsc=normalized),
        opener=opener,
        retries=retries,
        referer="https://easyeda.com/",
        sleep_seconds=sleep_seconds,
    )
    title, product_id = _product_info(payload, normalized)
    page_url = datasheet_page_url(title, product_id)
    page_html = _http_get(
        page_url, opener=opener, retries=retries, sleep_seconds=sleep_seconds
    )
    pdf_url = find_pdf_url(page_html, page_url)

    pdf_bytes = _http_get(
        pdf_url,
        opener=opener,
        retries=retries,
        referer=page_url,
        sleep_seconds=sleep_seconds,
    )
    if not pdf_bytes.startswith(b"%PDF-") or len(pdf_bytes) < 1024:
        raise NoPdfError(f"下载到的文件不是有效 PDF（{len(pdf_bytes)} bytes）：{pdf_url}")

    target_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = pdf_path.with_suffix(".pdf.tmp")
    tmp_path.write_bytes(pdf_bytes)
    tmp_path.replace(pdf_path)

    sha256 = _sha256(pdf_path)
    fetched_at = _now_iso()
    meta = {
        "lcsc": normalized,
        "title": title,
        "source_page": page_url,
        "pdf_url": pdf_url,
        "bytes": len(pdf_bytes),
        "sha256": sha256,
        "fetched_at": fetched_at,
    }
    meta_path.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    return Datasheet(
        lcsc=normalized,
        path=str(pdf_path),
        sha256=sha256,
        bytes=len(pdf_bytes),
        source_page=page_url,
        pdf_url=pdf_url,
        fetched_at=fetched_at,
        cached=False,
    )
