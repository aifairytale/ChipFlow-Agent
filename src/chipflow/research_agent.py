"""用 LangGraph 编排「会联网查资料」的 Agent。

图结构和官方 ReAct 示例一样，只是工具换成了 `web_search` / `fetch_page`：

    START → agent ─┬─(要搜索/开网页)→ tools → agent  ← 循环
                   └─(能回答了)→ END

重点看它怎么做到「多轮」：模型先搜一次，看到摘要后觉得不够，再打开某个链接，
必要时换个关键词重搜——**轮次是模型决定的，不是代码写死的**。

运行：
    uv run chipflow-research
    uv run chipflow-research "嘉立创 PCB 4 层板阻抗控制有什么要求？"
"""

from __future__ import annotations

import os
import sys
from functools import lru_cache
from typing import Any

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from chipflow.web_search import TOOLS

load_dotenv()

SYSTEM_PROMPT = """你是芯流 ChipFlow 的资料检索助手，负责为硬件设计决策查找依据。

工作方式：
1. 先用 web_search 检索，关键词要具体（带上型号、标准号、厂商名）。
2. 摘要不足以判断时，用 fetch_page 打开最相关的 1~2 个链接看正文。
3. 信息仍不充分就换关键词再搜，最多再搜 2 轮。

回答要求：
- 结论在前，依据在后。
- 每个事实后面标注来源编号，例如「4 层板建议阻抗控制在 ±10% [2]」。
- 只用检索到的内容作答；没查到就明确说「未检索到」，不要凭记忆编造数字。
- 用中文回答，控制在 300 字以内。
"""

DEFAULT_QUESTION = "LangGraph 里 interrupt() 是做什么的？给个用途说明就行。"

# 搜索类任务轮次比普通问答多，但仍要设上限防止模型反复搜同一个词。
RECURSION_LIMIT = 25


@lru_cache(maxsize=1)
def get_llm_with_tools():
    """构造挂了搜索工具的模型客户端（懒加载，缺 Key 时才报错）。"""
    api_key = os.getenv("DEEPSEEK_API_KEY")
    if not api_key:
        raise RuntimeError("缺少 DEEPSEEK_API_KEY，请复制 .env.example 为 .env 并填写")

    llm = ChatOpenAI(
        model=os.getenv("DEEPSEEK_MODEL", "deepseek-chat"),
        api_key=api_key,
        base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        temperature=0,
        timeout=90,
        max_retries=2,
    )
    return llm.bind_tools(TOOLS)


def build_graph():
    def agent(state: MessagesState) -> dict[str, Any]:
        messages = [SystemMessage(SYSTEM_PROMPT), *state["messages"]]
        return {"messages": [get_llm_with_tools().invoke(messages)]}

    builder = StateGraph(MessagesState)
    builder.add_node("agent", agent)
    builder.add_node("tools", ToolNode(TOOLS))

    builder.add_edge(START, "agent")
    # 结束分支由 tools_condition 返回 "__end__" 决定，不需要额外接 END
    builder.add_conditional_edges("agent", tools_condition)
    builder.add_edge("tools", "agent")

    return builder.compile()


graph = build_graph()


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    question = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_QUESTION
    print(f"问题: {question}\n")

    state: dict[str, Any] = {}
    seen = 0
    tool_calls = 0

    for state in graph.stream(
        {"messages": [HumanMessage(question)]},
        stream_mode="values",
        config={"recursion_limit": RECURSION_LIMIT},
    ):
        for message in state["messages"][seen:]:
            kind = message.__class__.__name__
            calls = getattr(message, "tool_calls", None) or []

            if kind == "ToolMessage":
                tool_calls += 1
                preview = str(message.content).replace("\n", " ")
                print(f"[tools] {message.name} → {preview[:160]}…")
            elif calls:
                for call in calls:
                    print(f"[agent] 调用 {call['name']}({call['args']})")
            elif message.content:
                print(f"\n[{kind}]\n{message.content}")

        seen = len(state["messages"])

    print(f"\n=== 工具调用 {tool_calls} 次，共 {len(state['messages'])} 条消息 ===")


if __name__ == "__main__":
    main()
