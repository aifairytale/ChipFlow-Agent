"""节点 2 的 PDF 预处理（纯脚本，不启 agent、不联网）。

把电子版数据手册拆成 agent 能直接读的材料：

    <prepare_dir>/
        manifest.json              # 页数、每页文本字数、图片数、空文本页
        text/page-001.txt ...      # 每页文本层
        pages/page-001.png ...     # 每页渲染图（给视觉模型核对图形）
        images/page-001-img-01.png # 页面内嵌图（可选）

本流程只处理电子版 PDF（有文本层），**不做 OCR**。某页文本层为空时
按“整页图”处理：直接渲染成页面图给模型看；渲染也读不出就如实报缺失。
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pymupdf

# 少于这个字符数视为“文本层为空”（多见于整页图 / 矢量图）。
TEXT_MIN_CHARS = 20
# 宽或高小于该像素的内嵌图（图标、logo）不提取。
SMALL_IMAGE_PX = 64
# 页面渲染 DPI；150 足够看清引脚表与应用电路，又不会让 PNG 过大。
DEFAULT_DPI = 150
# 超过这么多页时只渲染“空文本页 + 含关键词的页”，避免一次给模型太多图。
MAX_RENDER_PAGES = 60
# 关键页关键词（小写匹配）：典型应用、引脚、极限参数、电气特性、Layout。
KEY_PAGE_HINTS = (
    "typical application",
    "application circuit",
    "pin configuration",
    "pin description",
    "absolute maximum",
    "electrical characteristics",
    "recommended layout",
    "recommended land pattern",
    "land pattern",
    "package reference",
    "block diagram",
    "pcb layout guide",
    "layout",
    "典型应用",
    "引脚",
    "极限参数",
    "电气特性",
    "布局",
    "封装",
    "框图",
)


class PdfPrepareError(RuntimeError):
    """PDF 无法打开 / 不是有效 PDF。"""


def sha256_file(path: str | Path) -> str:
    """计算文件 sha256（与节点 1 的 meta.json 对齐）。"""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _page_name(page_number: int, suffix: str) -> str:
    return f"page-{page_number:03d}.{suffix}"


def _text_path(out_dir: Path, page_number: int) -> Path:
    return out_dir / "text" / _page_name(page_number, "txt")


def _render_path(out_dir: Path, page_number: int) -> Path:
    return out_dir / "pages" / _page_name(page_number, "png")


def _should_render(page_number: int, text: str, empty_text: bool, total_pages: int) -> bool:
    """决定是否渲染页面图。

    页数不多时全部渲染；页数过多时只渲染空文本页与关键页，控制 token 与磁盘。
    """
    if total_pages <= MAX_RENDER_PAGES:
        return True
    if empty_text:
        return True
    lowered = text.lower()
    return any(hint in lowered for hint in KEY_PAGE_HINTS)


def _extract_page_images(
    doc: pymupdf.Document,
    page: pymupdf.Page,
    page_number: int,
    out_dir: Path,
) -> int:
    """提取页面内嵌位图，返回成功写出的图片数。小图跳过。"""
    count = 0
    for image_index, image in enumerate(page.get_images(full=True), start=1):
        xref = image[0]
        try:
            info = doc.extract_image(xref)
        except Exception:  # noqa: BLE001 - 损坏的图不应让整份手册失败
            continue
        width = int(info.get("width") or 0)
        height = int(info.get("height") or 0)
        if width < SMALL_IMAGE_PX or height < SMALL_IMAGE_PX:
            continue
        image_bytes = info.get("image")
        if not image_bytes:
            continue
        extension = str(info.get("ext") or "png").lower()
        target = out_dir / "images" / (
            f"page-{page_number:03d}-img-{image_index:02d}.{extension}"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(image_bytes)
        count += 1
    return count


def prepare_pdf(
    pdf_path: str | Path,
    out_dir: str | Path,
    *,
    dpi: int = DEFAULT_DPI,
) -> dict[str, Any]:
    """拆解 PDF 并写 `manifest.json`，返回 manifest 内容。

    `out_dir` 会被清空后重建（只清本函数管理的 text/pages/images 子目录），
    避免上一次运行的残留页误导 agent。
    """
    pdf_path = Path(pdf_path)
    out_dir = Path(out_dir)
    if not pdf_path.is_file():
        raise PdfPrepareError(f"PDF 不存在：{pdf_path}")
    if pdf_path.read_bytes()[:5] != b"%PDF-":
        raise PdfPrepareError(f"不是有效 PDF：{pdf_path}")

    for sub in ("text", "pages", "images"):
        target = out_dir / sub
        if target.is_dir():
            for child in target.iterdir():
                if child.is_file():
                    child.unlink()
        target.mkdir(parents=True, exist_ok=True)

    try:
        doc = pymupdf.open(pdf_path)
    except Exception as exc:  # noqa: BLE001 - PyMuPDF 抛出的异常类型不固定
        raise PdfPrepareError(f"PDF 无法打开：{pdf_path}（{exc}）") from exc

    total_pages = doc.page_count
    manifest_pages: list[dict[str, Any]] = []
    empty_text_pages: list[int] = []
    rendered_pages: list[int] = []
    image_count = 0

    try:
        for index in range(total_pages):
            page_number = index + 1
            page = doc.load_page(index)
            zoom = dpi / 72.0
            width_px = math.ceil(page.rect.width * zoom)
            height_px = math.ceil(page.rect.height * zoom)
            text = page.get_text("text") or ""
            text_chars = len(text.strip())
            empty_text = text_chars < TEXT_MIN_CHARS

            text_path = _text_path(out_dir, page_number)
            text_path.write_text(text, encoding="utf-8")

            page_image_count = _extract_page_images(doc, page, page_number, out_dir)
            image_count += page_image_count

            rendered = _should_render(
                page_number, text, empty_text, total_pages
            )
            if rendered:
                pixmap = page.get_pixmap(dpi=dpi)
                pixmap.save(_render_path(out_dir, page_number))
                rendered_pages.append(page_number)

            if empty_text:
                empty_text_pages.append(page_number)

            manifest_pages.append(
                {
                    "page": page_number,
                    "width": width_px,
                    "height": height_px,
                    "text_chars": text_chars,
                    "empty_text": empty_text,
                    "images": page_image_count,
                    "rendered": rendered,
                }
            )
    finally:
        doc.close()

    manifest = {
        "pdf": str(pdf_path),
        "sha256": sha256_file(pdf_path),
        "pages": total_pages,
        "dpi": dpi,
        "empty_text_pages": empty_text_pages,
        "rendered_pages": rendered_pages,
        "images_extracted": image_count > 0,
        "image_count": image_count,
        "page_list": manifest_pages,
        "prepared_at": _now_iso(),
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest
