"""可插拔的联网搜索能力，供 LangGraph 节点 / Agent 调用。

LangGraph 本身**不**提供搜索——它只负责编排。搜索能力来自这里的工具：
模型通过 function calling 请求调用，LangGraph 负责把调用路由到 `ToolNode` 并回灌结果。

三个后端，按需自动选择并互相降级：

| 后端 | 需要 Key | 适用 | 说明 |
| --- | --- | --- | --- |
| `tavily` | `TAVILY_API_KEY` | 中英文 | 官方推荐的搜索 API，返回已抽取正文，**生产首选** |
| `sogou` | 否 | 中文 | 解析搜狗结果页，中文硬件/工程资料命中率高 |
| `bing` | 否 | 英文 | 解析 Bing 结果页，技术文档类查询表现好 |

无 Key 时走 HTML 解析后端，够本地开发用；但抓页面会受反爬、限流影响，
**正式环境请换成 Tavily / SerpAPI / Bing Web Search API 这类正式接口**。
"""

from __future__ import annotations

import base64
import html
import json
import os
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from html.parser import HTMLParser

from langchain_core.tools import tool

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

DEFAULT_MAX_RESULTS = 5
HTTP_TIMEOUT = 20
CJK_RE = re.compile(r"[\u4e00-\u9fff]")


@dataclass(frozen=True)
class SearchHit:
    """一条搜索结果。"""

    title: str
    url: str
    snippet: str


# ---------------------------------------------------------------------------
# HTTP 基础
# ---------------------------------------------------------------------------
def _request(
    url: str,
    *,
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = HTTP_TIMEOUT,
) -> bytes:
    merged = {
        "User-Agent": USER_AGENT,
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
    }
    if headers:
        merged.update(headers)

    req = urllib.request.Request(url, data=data, headers=merged)
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read()


def _decode_html(raw: bytes) -> str:
    """尽量按页面声明解码，失败退回 UTF-8。"""
    match = re.search(rb'charset=["\']?([\w-]+)', raw[:2048], re.I)
    encodings = [match.group(1).decode("ascii", "ignore")] if match else []
    encodings += ["utf-8", "gbk"]

    for encoding in encodings:
        try:
            return raw.decode(encoding, "strict")
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", "ignore")


def _clean_text(fragment: str) -> str:
    """去标签、反转义、压缩空白。"""
    text = re.sub(r"<!--.*?-->", "", fragment, flags=re.S)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------------------------------
# 后端 1：Tavily（正式接口，生产首选）
# ---------------------------------------------------------------------------
def _search_tavily(query: str, max_results: int) -> list[SearchHit]:
    api_key = os.getenv("TAVILY_API_KEY")
    if not api_key:
        raise RuntimeError("未设置 TAVILY_API_KEY")

    payload = json.dumps(
        {
            "query": query,
            "max_results": max_results,
            "search_depth": "basic",
            "include_answer": False,
        }
    ).encode("utf-8")

    raw = _request(
        "https://api.tavily.com/search",
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
    )

    return [
        SearchHit(
            title=(item.get("title") or "").strip(),
            url=(item.get("url") or "").strip(),
            snippet=(item.get("content") or "").strip(),
        )
        for item in json.loads(raw).get("results", [])
    ]


# ---------------------------------------------------------------------------
# 后端 2：Bing（英文强）
# ---------------------------------------------------------------------------
def _unwrap_bing_url(url: str) -> str:
    """Bing 有时把结果包成 bing.com/ck/a?...&u=a1<base64>，这里还原真实地址。"""
    parsed = urllib.parse.urlparse(url)
    if "bing.com" not in parsed.netloc or not parsed.path.startswith("/ck/a"):
        return url

    token = urllib.parse.parse_qs(parsed.query).get("u", [""])[0]
    if not token.startswith("a1"):
        return url

    payload = token[2:]
    payload += "=" * (-len(payload) % 4)  # 补 base64 padding
    try:
        return base64.urlsafe_b64decode(payload).decode("utf-8", "ignore")
    except Exception:  # noqa: BLE001 - 解析失败就用原链接
        return url


def parse_bing_html(page: str) -> list[SearchHit]:
    """从 Bing 结果页 HTML 中抽取标题、链接、摘要（抽出来便于离线测试）。"""
    hits: list[SearchHit] = []

    for block in re.findall(r'<li class="b_algo".*?</li>', page, re.S):
        heading = re.search(
            r'<h2[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', block, re.S
        )
        if not heading:
            continue

        url = _unwrap_bing_url(html.unescape(heading.group(1)))
        title = _clean_text(heading.group(2))

        snippet_match = re.search(
            r'<p[^>]*class="[^"]*b_lineclamp[^"]*"[^>]*>(.*?)</p>', block, re.S
        ) or re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
        snippet = _clean_text(snippet_match.group(1)) if snippet_match else ""

        if title and url.startswith("http"):
            hits.append(SearchHit(title=title, url=url, snippet=snippet))

    return hits


def _search_bing(query: str, max_results: int) -> list[SearchHit]:
    params = urllib.parse.urlencode(
        {"q": query, "count": max(max_results, 10), "setlang": "zh-CN"}
    )
    raw = _request(f"https://www.bing.com/search?{params}")
    return parse_bing_html(_decode_html(raw))[:max_results]


# ---------------------------------------------------------------------------
# 后端 3：搜狗（中文强）
# ---------------------------------------------------------------------------
SOGOU_LINK_RE = re.compile(r'window\.location\.replace\("([^"]+)"\)')


def _resolve_sogou_link(link: str) -> str:
    """搜狗结果链接是 /link?url=xxx 跳转页，正文里用 JS 写着真实地址。"""
    try:
        body = _request(link, timeout=10).decode("utf-8", "ignore")
        match = SOGOU_LINK_RE.search(body)
        if match:
            return match.group(1)
    except Exception:  # noqa: BLE001 - 解析不出就退回跳转链接
        pass
    return link


def parse_sogou_html(page: str, resolve_urls: bool = False) -> list[SearchHit]:
    """从搜狗结果页抽取结果（resolve_urls=True 时并发还原真实链接）。"""
    raw: list[tuple[str, str, str]] = []

    blocks = re.split(r'<div class="vrwrap"', page)
    for block in blocks[1:]:
        heading = re.search(
            r'<h3[^>]*class="[^"]*vr-title[^"]*"[^>]*>.*?<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
            block,
            re.S,
        )
        if not heading:
            continue

        href = html.unescape(heading.group(1))
        url = urllib.parse.urljoin("https://www.sogou.com", href)
        title = _clean_text(heading.group(2))

        snippet_match = re.search(
            r'<div[^>]*class="[^"]*(?:space-txt|text-layout)[^"]*"[^>]*>(.*?)</div>', block, re.S
        )
        snippet = _clean_text(snippet_match.group(1)) if snippet_match else ""

        if title and url.startswith("http"):
            raw.append((title, url, snippet))

    if resolve_urls and raw:
        with ThreadPoolExecutor(max_workers=min(5, len(raw))) as pool:
            resolved = list(pool.map(lambda item: _resolve_sogou_link(item[1]), raw))
        raw = [(t, r, s) for (t, _old, s), r in zip(raw, resolved)]

    seen: set[str] = set()
    hits: list[SearchHit] = []
    for title, url, snippet in raw:
        if url in seen:
            continue
        seen.add(url)
        hits.append(SearchHit(title=title, url=url, snippet=snippet))
    return hits


def _search_sogou(query: str, max_results: int) -> list[SearchHit]:
    params = urllib.parse.urlencode({"query": query})
    raw = _request(f"https://www.sogou.com/web?{params}")
    return parse_sogou_html(_decode_html(raw), resolve_urls=True)[:max_results]


# ---------------------------------------------------------------------------
# 相关性校验：抓页面容易被反爬塞回无关结果，这里兜一层
# ---------------------------------------------------------------------------
def _tokens(text: str) -> tuple[set[str], set[str]]:
    latin = {t.lower() for t in re.findall(r"[A-Za-z][A-Za-z0-9_\-.]{2,}", text)}
    cjk: set[str] = set()
    for run in re.findall(r"[\u4e00-\u9fff]+", text):
        cjk.update(run[i : i + 2] for i in range(len(run) - 1))
    return latin, cjk


def looks_relevant(query: str, hits: list[SearchHit]) -> bool:
    """结果里是否至少出现一个查询词（拉丁词或中文二元组）。

    搜索引擎在反爬/限流时可能返回一张与查询无关的页面，这种结果宁可判定失败，
    也不要喂给模型——喂进去只会诱发幻觉。
    """
    query_latin, query_cjk = _tokens(query)
    if not query_latin and not query_cjk:
        return True

    corpus = " ".join(f"{h.title} {h.snippet} {h.url}" for h in hits)
    corpus_latin, corpus_cjk = _tokens(corpus)

    return bool(query_latin & corpus_latin) or bool(query_cjk & corpus_cjk)


# ---------------------------------------------------------------------------
# 统一入口
# ---------------------------------------------------------------------------
def backend_order(query: str) -> list[str]:
    """按查询语言排后端顺序：中文先搜狗，其余先 Bing；有 Tavily 永远排第一。"""
    chinese_first = ["sogou", "bing"]
    english_first = ["bing", "sogou"]
    order = chinese_first if CJK_RE.search(query) else english_first
    return (["tavily"] if os.getenv("TAVILY_API_KEY") else []) + order


_BACKENDS = {
    "tavily": _search_tavily,
    "sogou": _search_sogou,
    "bing": _search_bing,
}


def search(
    query: str,
    max_results: int = DEFAULT_MAX_RESULTS,
    backend: str | None = None,
) -> tuple[list[SearchHit], str]:
    """执行搜索，返回 (结果列表, 实际使用的后端名)。"""
    order = [backend] if backend else backend_order(query)
    errors: list[str] = []

    for name in order:
        try:
            hits = _BACKENDS[name](query, max_results)
        except Exception as exc:  # noqa: BLE001 - 后端失败要能自动降级
            errors.append(f"{name}: {type(exc).__name__}: {exc}")
            continue

        if not hits:
            errors.append(f"{name}: 返回 0 条结果")
            continue
        if not looks_relevant(query, hits):
            errors.append(f"{name}: 结果与查询无关（可能被反爬降级）")
            continue

        return hits, name

    raise RuntimeError("所有搜索后端都失败 —— " + " | ".join(errors))


# ---------------------------------------------------------------------------
# 网页正文抓取
# ---------------------------------------------------------------------------
class _TextExtractor(HTMLParser):
    """把 HTML 压成纯文本：跳过脚本/样式/导航区，保留正文段落。"""

    SKIP_TAGS = {"script", "style", "noscript", "svg", "head", "iframe", "template"}
    BLOCK_TAGS = {
        "p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self._skip_depth = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ANN001
        if tag == "title":
            self._in_title = True
        if tag in self.SKIP_TAGS:
            self._skip_depth += 1
        elif tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        if tag in self.SKIP_TAGS and self._skip_depth:
            self._skip_depth -= 1
        elif tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
            return
        if self._skip_depth == 0 and data.strip():
            self.parts.append(data)

    def text(self) -> str:
        joined = "".join(self.parts)
        lines = [re.sub(r"[ \t\u3000]+", " ", line).strip() for line in joined.splitlines()]
        return "\n".join(line for line in lines if line)


def html_to_text(page: str) -> tuple[str, str]:
    """返回 (标题, 正文纯文本)。"""
    parser = _TextExtractor()
    parser.feed(page)
    return re.sub(r"\s+", " ", parser.title).strip(), parser.text()


def fetch(url: str, max_chars: int = 3000) -> tuple[str, str]:
    """抓取网页并返回 (标题, 正文截断)。"""
    raw = _request(url)
    title, text = html_to_text(_decode_html(raw))
    if len(text) > max_chars:
        text = text[:max_chars] + f"\n…（已截断，原文 {len(text)} 字）"
    return title, text


# ---------------------------------------------------------------------------
# LangChain 工具封装：模型看到的就是这两个函数
# ---------------------------------------------------------------------------
def format_hits(hits: list[SearchHit], backend: str) -> str:
    """把结果排成带编号的清单，方便模型用 [1][2] 引用来源。"""
    if not hits:
        return "没有找到相关结果。"

    lines = [f"（后端: {backend}，共 {len(hits)} 条）"]
    for index, hit in enumerate(hits, start=1):
        lines.append(f"[{index}] {hit.title}")
        lines.append(f"    URL: {hit.url}")
        if hit.snippet:
            lines.append(f"    摘要: {hit.snippet}")
    return "\n".join(lines)


@tool
def web_search(query: str, max_results: int = DEFAULT_MAX_RESULTS) -> str:
    """联网搜索，返回标题、URL 和摘要。

    Args:
        query: 搜索关键词。中文资料用中文问，英文技术文档用英文问，命中率更高。
        max_results: 返回条数，默认 5，最多 10。
    """
    max_results = max(1, min(int(max_results), 10))
    try:
        hits, backend = search(query, max_results=max_results)
    except Exception as exc:  # noqa: BLE001 - 把失败原因原样交给模型判断
        return f"搜索失败：{type(exc).__name__}: {exc}"
    return format_hits(hits, backend)


@tool
def fetch_page(url: str, max_chars: int = 3000) -> str:
    """打开网页并返回正文纯文本，用于查看搜索结果摘要之外的细节。

    Args:
        url: 要打开的网址，必须来自 web_search 返回的 URL。
        max_chars: 最多返回多少字符，默认 3000。
    """
    try:
        title, text = fetch(url, max_chars=max_chars)
    except Exception as exc:  # noqa: BLE001
        return f"抓取失败：{type(exc).__name__}: {exc}"
    return f"标题: {title}\nURL: {url}\n\n{text}"


TOOLS = [web_search, fetch_page]
