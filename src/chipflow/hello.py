"""最小可运行的 LangGraph 示例：START → greet → compose → END。

这是「Hello World」级别的图，不依赖任何模型 API Key：
节点是普通的 Python 函数，LangGraph 负责在节点之间传递共享状态。
"""

from __future__ import annotations

import sys
from typing import TypedDict

from langgraph.graph import END, START, StateGraph


class HelloState(TypedDict, total=False):
    """在节点之间流转的共享状态。

    total=False 表示调用时只需要提供 name，其余字段由节点逐步填充。
    """

    name: str
    greeting: str
    message: str
    trace: list[str]


def greet(state: HelloState) -> dict:
    """节点 1：根据 name 生成问候语。"""
    name = state.get("name", "").strip() or "LangGraph"
    return {
        "greeting": f"你好，{name}！",
        "trace": [*state.get("trace", []), "greet"],
    }


def compose(state: HelloState) -> dict:
    """节点 2：把问候语组装成最终消息。"""
    return {
        "message": f"{state['greeting']} 这是你的第一个 LangGraph 工作流。",
        "trace": [*state.get("trace", []), "compose"],
    }


def build_graph():
    """构建并编译状态图。"""
    builder = StateGraph(HelloState)
    builder.add_node("greet", greet)
    builder.add_node("compose", compose)
    builder.add_edge(START, "greet")
    builder.add_edge("greet", "compose")
    builder.add_edge("compose", END)
    return builder.compile()


# LangGraph CLI / LangGraph Server 通过这个变量发现图。
graph = build_graph()


def main() -> None:
    """命令行入口：uv run chipflow-hello"""
    # Windows 控制台默认可能是 GBK，固定为 UTF-8 避免中文输出乱码。
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    name = sys.argv[1] if len(sys.argv) > 1 else "ChipFlow"
    result = graph.invoke({"name": name})

    print("=== LangGraph Hello World ===")
    print(f"执行过的节点: {' -> '.join(result['trace'])}")
    print(f"最终消息: {result['message']}")


if __name__ == "__main__":
    main()
