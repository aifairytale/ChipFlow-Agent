"""Hello World 图的最小单元测试，验证环境可用、节点顺序正确。

运行：uv run pytest
"""

from __future__ import annotations

from chipflow.hello import build_graph


def test_graph_runs_nodes_in_order() -> None:
    graph = build_graph()
    result = graph.invoke({"name": "测试"})

    assert result["trace"] == ["greet", "compose"]
    assert result["greeting"] == "你好，测试！"
    assert result["message"] == "你好，测试！ 这是你的第一个 LangGraph 工作流。"


def test_graph_falls_back_to_default_name() -> None:
    graph = build_graph()
    result = graph.invoke({})

    assert result["greeting"] == "你好，LangGraph！"
