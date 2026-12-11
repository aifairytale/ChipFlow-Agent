"""web_search 模块的离线测试：只测解析与路由逻辑，不访问网络。

运行：uv run pytest
"""

from __future__ import annotations

import base64

from chipflow.web_search import (
    SearchHit,
    backend_order,
    format_hits,
    html_to_text,
    looks_relevant,
    parse_bing_html,
    parse_sogou_html,
)

BING_PAGE = """
<ol id="b_results">
  <li class="b_algo" data-id iid=SERP.1>
    <h2><a href="https://docs.langchain.com/oss/python/langgraph/interrupts" h="ID=SERP,1">
      Interrupts in LangGraph</a></h2>
    <div class="b_caption"><p class="b_lineclamp3">Pause a graph with interrupt() and resume
      it with Command(resume=...).</p></div>
  </li>
  <li class="b_algo">
    <h2><a href="https://www.bing.com/ck/a?!&amp;u=a1{u}&amp;ntb=1">Wrapped result</a></h2>
    <div class="b_caption"><p class="b_lineclamp2">second snippet</p></div>
  </li>
  <li class="b_algo"><div>no heading here</div></li>
</ol>
"""

SOGOU_PAGE = """
<div class="vrwrap">
  <h3 class="vr-title ellipsis" vrcid="title.1">
    <a class=" " target="_blank" href="/link?url=abc123"><em>阻抗</em>计算神器使用说明</a>
  </h3>
  <div class="text-layout">
    <div class="fz-mid space-txt">先选板层、板厚、铜厚，再输入目标阻抗值。</div>
  </div>
</div>
<div class="vrwrap">
  <h3 class="vr-title"><a href="https://example.com/direct">直链结果</a></h3>
  <div class="text-layout"><div class="fz-mid space-txt">第二条摘要</div></div>
</div>
"""


def test_parse_bing_html_extracts_title_url_snippet() -> None:
    token = base64.urlsafe_b64encode(b"https://example.com/wrapped").decode().rstrip("=")
    page = BING_PAGE.format(u=token)
    hits = parse_bing_html(page)

    assert len(hits) == 2  # 第三条没有 h2，被跳过
    assert hits[0].title == "Interrupts in LangGraph"
    assert hits[0].url.startswith("https://docs.langchain.com/")
    assert "interrupt()" in hits[0].snippet
    # Bing 的 /ck/a 包装链接应被还原
    assert hits[1].url == "https://example.com/wrapped"


def test_parse_sogou_html_builds_absolute_links_without_network() -> None:
    hits = parse_sogou_html(SOGOU_PAGE, resolve_urls=False)

    assert len(hits) == 2
    # 相对链接补全为绝对地址
    assert hits[0].url == "https://www.sogou.com/link?url=abc123"
    assert hits[0].title == "阻抗计算神器使用说明"
    assert "板厚" in hits[0].snippet
    assert hits[1].url == "https://example.com/direct"


def test_parse_sogou_html_dedupes_by_url() -> None:
    duplicated = SOGOU_PAGE + SOGOU_PAGE
    hits = parse_sogou_html(duplicated, resolve_urls=False)
    assert len({h.url for h in hits}) == len(hits)


def test_looks_relevant_rejects_unrelated_serp() -> None:
    windows_hits = [
        SearchHit("通过 Windows 11 感受 AI", "https://microsoft.com/x", "Windows 帮助和学习"),
    ]
    assert looks_relevant("嘉立创 PCB 四层板 阻抗控制", windows_hits) is False

    good_hits = [
        SearchHit("嘉立创四层板阻抗控制", "https://jlc.com/a", "叠层与线宽怎么定"),
    ]
    assert looks_relevant("嘉立创 PCB 四层板 阻抗控制", good_hits) is True


def test_looks_relevant_matches_latin_tokens_case_insensitively() -> None:
    hits = [SearchHit("LangGraph interrupts", "https://docs.langchain.com/x", "human in the loop")]
    assert looks_relevant("langgraph INTERRUPT", hits) is True


def test_backend_order_prefers_sogou_for_chinese() -> None:
    order = backend_order("嘉立创 阻抗控制")
    assert order[0] == "sogou"
    assert order[-1] == "bing"


def test_backend_order_prefers_bing_for_english(monkeypatch) -> None:
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    order = backend_order("LangGraph interrupt")
    assert order == ["bing", "sogou"]


def test_backend_order_puts_tavily_first_when_key_present(monkeypatch) -> None:
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-fake")
    assert backend_order("anything")[0] == "tavily"


def test_format_hits_is_numbered_for_citation() -> None:
    text = format_hits(
        [SearchHit("标题一", "https://a.example", "摘要一")], "sogou"
    )
    assert "[1] 标题一" in text
    assert "https://a.example" in text
    assert "sogou" in text


def test_html_to_text_strips_scripts_and_keeps_paragraphs() -> None:
    page = (
        "<html><head><title>页面标题</title><style>.a{color:red}</style></head>"
        "<body><script>alert(1)</script><p>第一段正文</p><p>第二段正文</p></body></html>"
    )
    title, text = html_to_text(page)

    assert title == "页面标题"
    assert "第一段正文" in text
    assert "第二段正文" in text
    assert "alert" not in text
    assert "color:red" not in text
