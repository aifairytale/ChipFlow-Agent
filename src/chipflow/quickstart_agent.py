"""LangGraph 官方入门示例：带工具调用的 ReAct Agent。

这是 LangGraph 文档 Quickstart 里那个「Agent 会自己决定要不要查工具」的例子，
只把模型换成了 DeepSeek（OpenAI 兼容接口）：

    START → agent ─┬─(模型要求调工具)→ tools → agent   ← 循环
                   └─(模型给出最终回答)→ END

运行：
    uv run chipflow-agent
    uv run chipflow-agent "北京现在天气怎么样？"

图名 `agent` 已注册在 langgraph.json 中，也可以 `langgraph dev` 起来在 Studio 里点。
"""

from __future__ import annotations

import os
import sys
from functools import lru_cache
from typing import Any

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

load_dotenv()

# 系统提示词：约束 Agent 的角色和回答语言。
SYSTEM_PROMPT = (
    "你是一名硬件设计助理，回答简洁、给出可执行的结论。"
    "需要事实数据（天气、报价）时必须调用工具，不要凭记忆编造数字。"
)


# ---------------------------------------------------------------------------
# 1) 工具：普通 Python 函数 + @tool 装饰器，docstring 就是给模型看的说明书
# ---------------------------------------------------------------------------
@tool
def get_weather(city: str) -> str:
    """查询指定城市今天的天气。

    Args:
        city: 城市名，例如「北京」「深圳」。
    """
    # 示例用固定数据，避免依赖第三方天气 API；换成真实 HTTP 请求即可。
    fake_db = {
        "北京": "晴，18~27°C，西北风 3 级",
        "深圳": "多云转阵雨，24~31°C，湿度 82%",
        "上海": "阴，21~26°C，有轻度雾霾",
    }
    return fake_db.get(city, f"{city}：暂无观测数据")


@tool
def estimate_pcb_price(width_mm: int, height_mm: int, layers: int = 2) -> str:
    """估算嘉立创 PCB 打样价格（人民币，5 片，含基础工艺）。

    Args:
        width_mm: 板宽，单位毫米。
        height_mm: 板高，单位毫米。
        layers: 层数，2 或 4，默认 2。
    """
    area_cm2 = (width_mm / 10) * (height_mm / 10)
    unit_price = 0.35 if layers <= 2 else 0.9  # 元 / 平方厘米
    total = max(5.0, area_cm2 * unit_price)  # 5 元起步价
    return (
        f"{width_mm}×{height_mm} mm、{layers} 层、5 片："
        f"面积 {area_cm2:.1f} cm²，预估 ¥{total:.2f}"
    )


TOOLS = [get_weather, estimate_pcb_price]


# ---------------------------------------------------------------------------
# 2) 模型：DeepSeek 走 OpenAI 兼容协议，所以直接用 ChatOpenAI
# ---------------------------------------------------------------------------
@lru_cache(maxsize=1)
def get_llm_with_tools():
    """构造挂了工具的模型客户端。

    用 lru_cache 只建一次：建图时不会立刻校验 Key，
    真正跑图时才读 .env，这样 `langgraph dev` 在没配 Key 的机器上也能加载图。
    """
    api_key = os.getenv("DEEPSEEK_API_KEY")
    if not api_key:
        raise RuntimeError("缺少 DEEPSEEK_API_KEY，请复制 .env.example 为 .env 并填写")

    llm = ChatOpenAI(
        model=os.getenv("DEEPSEEK_MODEL", "deepseek-chat"),
        api_key=api_key,
        base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        temperature=0,
        timeout=60,
        max_retries=2,
    )
    return llm.bind_tools(TOOLS)


# ---------------------------------------------------------------------------
# 3) 建图：两个节点 + 一条条件边
# ---------------------------------------------------------------------------
def build_graph():
    def agent(state: MessagesState) -> dict[str, Any]:
        """推理节点：把对话历史交给模型，模型要么给答案，要么给工具调用请求。"""
        messages = [SystemMessage(SYSTEM_PROMPT), *state["messages"]]
        return {"messages": [get_llm_with_tools().invoke(messages)]}

    builder = StateGraph(MessagesState)
    builder.add_node("agent", agent)
    builder.add_node("tools", ToolNode(TOOLS))  # 负责执行模型请求的工具调用

    builder.add_edge(START, "agent")
    # tools_condition 读最后一条消息：有 tool_calls 就走 tools，否则直接结束
    builder.add_conditional_edges("agent", tools_condition)
    builder.add_edge("tools", "agent")  # 工具结果回灌给模型，形成 ReAct 循环

    return builder.compile()


# langgraph.json 通过这个变量发现图
graph = build_graph()


# ---------------------------------------------------------------------------
# 4) 命令行演示
# ---------------------------------------------------------------------------
DEFAULT_QUESTION = "深圳现在天气怎么样？我再画一块 100×80 mm 的四层板，大概多少钱？"


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    question = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_QUESTION
    print(f"用户: {question}\n")

    # stream_mode="values"：每个节点执行完吐出一次完整状态，方便看清循环了几轮
    state: dict[str, Any] = {}
    seen = 0  # 已经打印过的消息条数，避免重复输出历史

    for state in graph.stream(
        {"messages": [HumanMessage(question)]},
        stream_mode="values",
    ):
        for message in state["messages"][seen:]:
            kind = message.__class__.__name__
            calls = getattr(message, "tool_calls", None) or []

            if kind == "ToolMessage":
                # 工具执行结果，name 字段是工具名
                print(f"[tools] {message.name} → {message.content}")
            elif calls:
                for call in calls:
                    print(f"[agent] 决定调用工具: {call['name']}({call['args']})")
            elif message.content:
                print(f"[{kind}] {message.content}")

        seen = len(state["messages"])

    print(f"\n=== 共 {len(state['messages'])} 条消息 ===")


if __name__ == "__main__":
    main()
