"""ReAct Agent 示例的离线测试：不调用真实模型，只验证工具与路由逻辑。

运行：uv run pytest
"""

from __future__ import annotations

from langchain_core.messages import AIMessage

from chipflow.quickstart_agent import estimate_pcb_price, get_weather
from langgraph.prebuilt import tools_condition


def test_get_weather_returns_known_city() -> None:
    result = get_weather.invoke({"city": "深圳"})
    assert "多云" in result
    assert "°C" in result


def test_get_weather_falls_back_for_unknown_city() -> None:
    assert "暂无观测数据" in get_weather.invoke({"city": "火星"})


def test_estimate_pcb_price_scales_with_area_and_layers() -> None:
    two_layer = estimate_pcb_price.invoke(
        {"width_mm": 100, "height_mm": 80, "layers": 2}
    )
    four_layer = estimate_pcb_price.invoke(
        {"width_mm": 100, "height_mm": 80, "layers": 4}
    )

    assert "80.0 cm²" in two_layer
    # 100×80mm = 80cm²，2 层 0.35 元/cm² = 28 元，4 层 0.9 元/cm² = 72 元
    assert "¥28.00" in two_layer
    assert "¥72.00" in four_layer


def test_tools_condition_routes_to_tools_when_model_requests_one() -> None:
    state = {
        "messages": [
            AIMessage(
                content="",
                tool_calls=[
                    {"name": "get_weather", "args": {"city": "北京"}, "id": "call_1"}
                ],
            )
        ]
    }
    assert tools_condition(state) == "tools"


def test_tools_condition_ends_when_model_answers() -> None:
    state = {"messages": [AIMessage(content="北京今天晴。")]}
    assert tools_condition(state) == "__end__"
