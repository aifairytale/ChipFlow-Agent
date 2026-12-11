# LangGraph 官方示例精讲：带工具的 ReAct Agent

> 对应代码：[`src/chipflow/quickstart_agent.py`](../src/chipflow/quickstart_agent.py)
> 运行：`uv run chipflow-agent`

这篇文档讲的例子，就是 LangGraph 官方文档 Quickstart 里的那张图：
**让模型自己决定要不要调工具、调哪个工具、调几次**，然后根据工具结果给最终答案。
模型换成了 DeepSeek（OpenAI 兼容协议），工具换成了和硬件相关的小函数。

---

## 1. 先看效果

一次运行的真实输出（未修改）：

```text
用户: 深圳现在天气怎么样？我再画一块 100×80 mm 的四层板，大概多少钱？

[HumanMessage] 深圳现在天气怎么样？我再画一块 100×80 mm 的四层板，大概多少钱？
[agent] 决定调用工具: get_weather({'city': '深圳'})
[agent] 决定调用工具: estimate_pcb_price({'width_mm': 100, 'height_mm': 80, 'layers': 4})
[tools] get_weather → 多云转阵雨，24~31°C，湿度 82%
[tools] estimate_pcb_price → 100×80 mm、4 层、5 片：面积 80.0 cm²，预估 ¥72.00
[AIMessage] **深圳天气**：多云转阵雨，24~31°C，湿度 82%，建议带伞。
             **PCB 报价**：100×80 mm、4 层、5 片，面积 80 cm²，预估 **¥72.00**...

=== 共 5 条消息 ===
```

注意三件事：

1. 你说的是一句自然语言，**没人告诉程序要调用哪两个工具**——是模型自己决定的；
2. 模型**一次并行**发了两个工具调用；
3. 工具跑完后，控制权又回到模型，它才写出最终答案。

这就是 **ReAct**（Reasoning + Acting）：想 → 做 → 看结果 → 再想，直到能回答为止。

---

## 2. 图长什么样

```
START → agent ─┬─(模型要求调工具)→ tools ─┐
               │                          │
               └─(模型给出最终回答)→ END   │
                                          │
        └─────────────回到 agent←──────────┘
```

编译后 `graph.get_graph().draw_mermaid()` 的输出：

```mermaid
graph TD;
	__start__([__start__]):::first
	agent(agent)
	tools(tools<hr/><small><em>__tools = get_weather, estimate_pcb_price</em></small>)
	__end__([__end__]):::last
	__start__ --> agent;
	agent -.-> __end__;
	agent -.-> tools;
	tools --> agent;
```

实线是固定边，虚线是条件边（由 `tools_condition` 在运行时判断走哪条）。

**只有两个节点**，但已经能表达任意轮次的循环：

| 节点 | 职责 | 是什么 |
| --- | --- | --- |
| `agent` | 调模型，产出「答案」或「工具调用请求」 | 普通函数 |
| `tools` | 执行模型请求的工具，把结果写回消息列表 | `ToolNode`（预置节点） |

---

## 3. 逐层拆解

### 3.1 工具（Tool）

```python
@tool
def get_weather(city: str) -> str:
    """查询指定城市今天的天气。

    Args:
        city: 城市名，例如「北京」「深圳」。
    """
    fake_db = {"北京": "晴，18~27°C，西北风 3 级", ...}
    return fake_db.get(city, f"{city}：暂无观测数据")
```

三个关键点：

1. **`@tool` 把普通函数变成 `StructuredTool`**：函数名 → 工具名，docstring → 工具描述，
   类型注解 `city: str` → JSON Schema 参数。**模型看到的就是这些内容**，所以 docstring
   要像写给同事看的说明书，而不是凑注释。
2. **只写类型注解、不写 pydantic 模型也行**，LangChain 会从签名自动推导参数结构；
   参数多、需要校验时再上 `args_schema`。
3. **返回值必须是字符串或可序列化对象**，它会变成一条 `ToolMessage` 塞回对话历史。

第二个工具故意做成多参数 + 默认值，演示怎么把业务公式交给工具算：

```python
@tool
def estimate_pcb_price(width_mm: int, height_mm: int, layers: int = 2) -> str:
    area_cm2 = (width_mm / 10) * (height_mm / 10)
    unit_price = 0.35 if layers <= 2 else 0.9
    total = max(5.0, area_cm2 * unit_price)
    return f"{width_mm}×{height_mm} mm、{layers} 层、5 片：面积 {area_cm2:.1f} cm²，预估 ¥{total:.2f}"
```

> **为什么用工具算价格而不是让模型算？**
> 模型算 100×80mm=80cm² → 80×0.9=72 这种两步算术基本不会错，但参数一多、公式一复杂就会漂。
> **凡是能写成确定公式的，就写进工具**——这也是 ChipFlow「古法编程」的同一思路：
> 模型负责调度，不负责算术。

### 3.2 模型（Model）

```python
@lru_cache(maxsize=1)
def get_llm_with_tools():
    """构造挂了工具的模型客户端。"""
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
```

DeepSeek 提供 OpenAI 兼容接口，所以**直接复用 `ChatOpenAI`**，只要把 `base_url` 指过去：

| 参数 | 值 | 说明 |
| --- | --- | --- |
| `base_url` | `https://api.deepseek.com` | 官方也接受 `.../v1` |
| `model` | `deepseek-chat` | 通用对话模型，支持 function calling |
| `temperature` | `0` | 要稳定的工具调用，别让它自由发挥 |

配置写在 `.env` 里（已被 `.gitignore` 忽略）：

```dotenv
DEEPSEEK_API_KEY=sk-...
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-chat
```

代码开头 `load_dotenv()` 负责把 `.env` 读进 `os.environ`。
`scripts/check_deepseek.py` 是配套的连通性自检脚本，先跑它确认 Key 有效。

> `get_llm_with_tools()` 包了 `@lru_cache`，而且在**节点内部**才调用。
> 好处是 `import` 模块、`langgraph dev` 加载图时不会因为缺 Key 直接崩；
> 只有在真正跑图的那一刻才校验凭据。缓存则保证一次进程内只建一个客户端。

下面这行是整张图能「自己动」的开关：

```python
return llm.bind_tools(TOOLS)
```

`bind_tools` 把工具的 JSON Schema 挂到每次请求的 `tools` 字段上。
模型据此返回结构化的 `tool_calls`，而不是一段需要正则解析的文本。

### 3.3 状态（State）

```python
from langgraph.graph import MessagesState

def agent(state: MessagesState) -> dict:
    ...
```

`MessagesState` 是官方预置的状态定义，等价于手写：

```python
class MessagesState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
```

两个要点：

- **状态就是一个 dict**，`messages` 是其中唯一字段。
- **`add_messages` 是 reducer**：节点返回 `{"messages": [新消息]}` 时，默认行为是覆盖，
  而 reducer 会改成**追加**。没有它，第二轮循环就会把历史冲掉，模型立刻「失忆」。

想在状态里加别的字段（比如 ChipFlow 需要的 `project_path`、`gate_status`），
就自己定义 `TypedDict` 并复用 `add_messages`：

```python
class MyState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    project_path: str      # 普通字段，默认覆盖
```

### 3.4 节点（Node）

```python
def agent(state: MessagesState) -> dict[str, Any]:
    messages = [SystemMessage(SYSTEM_PROMPT), *state["messages"]]
    return {"messages": [llm_with_tools.invoke(messages)]}
```

节点就是一个**读状态、返回状态增量的函数**。三个细节：

1. `SystemMessage` 每次拼在最前面。也可以只在第一轮加，但重新拼更简单、也便于改提示词。
2. **返回的是增量，不是完整状态**——LangGraph 用 reducer 合并。
3. 节点可以是同步函数、异步函数、类方法，只要签名是 `(state) -> dict`。

`tools` 节点直接用预置的 `ToolNode`：

```python
builder.add_node("tools", ToolNode(TOOLS))
```

它做四件事：读最后一条 `AIMessage` 的 `tool_calls` → 按名字找到工具 → 校验参数并执行 →
把每个结果包成 `ToolMessage`（带 `tool_call_id`，模型靠它对齐请求和结果）写回状态。

**工具名必须和 `ToolNode` 里的工具名一致**，否则运行时报 `KeyError`——这是最常见的坑。

### 3.5 边（Edge）与编译

```python
builder = StateGraph(MessagesState)
builder.add_node("agent", agent)
builder.add_node("tools", ToolNode(TOOLS))

builder.add_edge(START, "agent")                       # 入口
builder.add_conditional_edges("agent", tools_condition) # 分岔
builder.add_edge("tools", "agent")                     # 回环

graph = builder.compile()
```

`tools_condition` 是官方写好的路由函数，逻辑等价于：

```python
def tools_condition(state):
    last = state["messages"][-1]
    return "tools" if getattr(last, "tool_calls", None) else "__end__"
```

- 模型想调工具 → 走 `tools`
- 模型直接给答案 → 走 `__end__`（`END` 的内部名）

`compile()` 会做结构校验（是否有不可达节点、条件边是否覆盖所有分支等），
返回的 `CompiledGraph` 才有 `invoke` / `stream` / `get_graph()`。

> **为什么不用 `create_react_agent` 一行搞定？**
> `from langgraph.prebuilt import create_react_agent` 确实一行就能建出同样结构的图，
> 适合快速验证。但手写一遍才知道每个部件在哪、出了偏差该改哪里——
> ChipFlow 后面要在节点之间插人审门、加 `interrupt()`、接 `checkpointer` 做回退，
> 这些都必须落在手写的图上。

---

## 4. 运行时发生了什么

`graph.stream(..., stream_mode="values")` 每执行完一个节点，就吐出一次**完整状态快照**。
按顺序对应上面的真实输出：

| 轮次 | 节点 | 状态里新增的消息 | 说明 |
| --- | --- | --- | --- |
| 0 | — | `HumanMessage` | 初始输入 |
| 1 | `agent` | `AIMessage(tool_calls=[天气, 报价])` | 模型一次发两个调用 |
| 2 | `tools` | 两条 `ToolMessage` | `ToolNode` 并行执行 |
| 3 | `agent` | `AIMessage(最终答案)` | 没有 `tool_calls` → 下一跳 END |

**循环几轮，由模型决定**：问「北京天气」就 1 轮，问「先查天气再按温度推荐保暖方案」
可能 2 轮。为了让循环不至于跑飞，可以设上限：

```python
graph.invoke({"messages": [...]}, config={"recursion_limit": 10})
```

超过限制会抛 `GraphRecursionError`——**这是保护，不是 bug**。

### 三种常用调用方式

```python
# 1) 一次跑完，拿最终状态
result = graph.invoke({"messages": [HumanMessage("北京天气")]})
print(result["messages"][-1].content)

# 2) 按节点观察（本文用的）
for state in graph.stream(inputs, stream_mode="values"):
    print(state["messages"][-1])

# 3) 逐 token 流式输出（做 UI 时用）
for chunk, meta in graph.stream(inputs, stream_mode="messages"):
    if chunk.content and meta["langgraph_node"] == "agent":
        print(chunk.content, end="", flush=True)
```

---

## 5. 概念对照表

| 概念 | 在这个例子里 | 作用 |
| --- | --- | --- |
| State | `MessagesState` | 节点间共享的唯一数据载体 |
| Reducer | `add_messages` | 决定「新值怎么并进旧值」；这里是追加 |
| Node | `agent`、`tools` | 一次可验证的处理步骤 |
| Edge | `START→agent`、`tools→agent` | 固定执行顺序 |
| Conditional edge | `agent --tools_condition-->` | 运行时分支 |
| Tool | `get_weather`、`estimate_pcb_price` | 模型可调用的能力，契约写在 docstring + 类型里 |
| Checkpointer | 未使用 | 持久化状态，支持 `interrupt()` 人审门与回退 |

---

## 6. 常见坑

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `KeyError: 'xxx'` 在 `ToolNode` | 工具名和 `add_node`/条件边不一致 | 统一用 `TOOLS` 列表，别重复写字符串 |
| 模型从不调工具 | 工具 docstring 太笼统，或 temperature 过高 | 写清参数含义；`temperature=0` |
| 第二轮就「失忆」 | 忘了 `add_messages` reducer | 用 `MessagesState` 或自己加 `Annotated[..., add_messages]` |
| `GraphRecursionError` | 模型反复调同一个工具 | 查工具是否总返回空结果；加大 `recursion_limit` 兜底 |
| `401 Unauthorized` | `.env` 没加载或 Key 错 | 先跑 `scripts/check_deepseek.py` |
| 中文输出乱码 | Windows 控制台 GBK | 已统一 `sys.stdout.reconfigure(encoding="utf-8")` |

---

## 7. 下一步

这张图就是 ChipFlow 状态机的骨架。往它上面加东西的顺序建议是：

1. **加 Checkpointer**：`InMemorySaver` / `SqliteSaver` → 状态可持久化；
2. **加 `interrupt()`**：在节点里停下来等人签字，就是 G1–G14 人审门；
3. **加路由**：`add_conditional_edges` 按 `gate_status` 决定「继续 / 返工 / 终止」；
4. **加子图**：把 SCH 链路和 PCB 链路各做成一个子图，主图只负责编排。
