# LangGraph 开发环境 / Hello World

本仓库已经搭好一个最小可运行的 LangGraph 环境，作为 ChipFlow 状态机的起点。
仓库里有三张图：

| 图 | 文件 | 需要 API Key | 说明 |
| --- | --- | --- | --- |
| `hello` | `src/chipflow/hello.py` | 否 | 最小示例：`START → greet → compose → END` |
| `agent` | `src/chipflow/quickstart_agent.py` | 是 | 官方 Quickstart 的 ReAct Agent，接入 DeepSeek |
| `research` | `src/chipflow/research_agent.py` | 是 | 联网检索 Agent：搜索 + 抓正文 + 来源引用 |

文档：
[ReAct Agent 逐行精讲](langgraph-agent-tutorial.md) · [LangGraph 与网络搜索](langgraph-web-search.md)

## 1. 环境要求

| 组件 | 版本 |
| --- | --- |
| Python | 3.11+ |
| uv | 0.11+ |
| LangGraph | 1.2.25 |
| langgraph-cli（开发服务器） | 0.4.45 |
| langchain-openai | 1.8.7 |

依赖锁定在 `pyproject.toml` 与 `uv.lock` 中，`uv sync` 会按锁文件重建 `.venv`。

## 2. 目录结构

```text
.
├── langgraph.json              # LangGraph CLI / Server 配置（注册 hello / agent / research）
├── pyproject.toml              # 项目与依赖
├── uv.lock                     # 依赖锁文件
├── .env.example                # 凭据模板，复制为 .env 后填写
├── docs/
│   ├── langgraph-quickstart.md       # 本文档
│   ├── langgraph-agent-tutorial.md   # ReAct Agent 讲解
│   └── langgraph-web-search.md       # 联网搜索方案
├── scripts/
│   ├── langgraph.cmd           # CLI 包装（推荐，Windows 开箱即用）
│   ├── langgraph.ps1           # 同上，PowerShell 版
│   ├── check_deepseek.py       # DeepSeek 凭据连通性自检
│   └── smoke_test.py           # 经开发服务器调用图的连通性测试
├── tests/
│   ├── test_hello.py
│   ├── test_quickstart_agent.py
│   └── test_web_search.py
└── src/
    └── chipflow/
        ├── __init__.py
        ├── hello.py            # Hello World 图，导出 graph
        ├── quickstart_agent.py # ReAct Agent 图，导出 graph
        ├── research_agent.py   # 联网检索 Agent 图，导出 graph
        └── web_search.py       # 搜索/抓取工具（Tavily / 搜狗 / Bing）
```

## 3. 配置 DeepSeek 凭据

```powershell
Copy-Item .env.example .env   # 然后填入自己的 Key
uv run python scripts/check_deepseek.py
```

`.env`：

```dotenv
DEEPSEEK_API_KEY=sk-...
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-chat
```

自检脚本会打印脱敏后的 Key、模型名，并发一次最小对话请求。预期结尾：

```text
[OK] DeepSeek 接口可用
```

`.env` 已被 `.gitignore` 忽略，**不要提交**；`.env.example` 只放占位符。

## 3. 运行 Hello World

```powershell
uv sync                # 按锁文件安装依赖（首次 / 拉取代码后）
uv run chipflow-hello  # 运行示例
```

预期输出：

```text
=== LangGraph Hello World ===
执行过的节点: greet -> compose
最终消息: 你好，ChipFlow！ 这是你的第一个 LangGraph 工作流。
```

传一个名字也可以：

```powershell
uv run chipflow-hello 小芯
uv run python -m chipflow.hello 小芯
```

跑单元测试：

```powershell
uv run pytest -q
# 17 passed（hello 2 + agent 5 + web_search 10，后两组都不需要真实网络/模型）
```

## 4. 运行 ReAct Agent 与联网检索示例

```powershell
uv run chipflow-agent
uv run chipflow-agent "北京现在天气怎么样？"

uv run chipflow-research
uv run chipflow-research "嘉立创四层板做阻抗控制，线宽和叠层大概怎么定？"
```

`chipflow-agent` 演示「模型决定调哪个工具」；`chipflow-research` 演示「多轮搜索 + 抓正文 + 来源引用」。

- ReAct Agent 逐行讲解：[langgraph-agent-tutorial.md](langgraph-agent-tutorial.md)
- 联网搜索方案与坑：[langgraph-web-search.md](langgraph-web-search.md)

## 5. 启动 LangGraph 开发服务器

```powershell
scripts\langgraph.cmd dev --no-browser --no-reload --port 2024
```

启动后：

- Agent Server API：<http://127.0.0.1:2024>
- OpenAPI 文档：<http://127.0.0.1:2024/docs>
- 图名：`hello`、`agent`、`research`（配置在 `langgraph.json`，凭据从 `.env` 注入）

另开一个终端，验证服务器确实能跑图：

```powershell
uv run python scripts/smoke_test.py
```

预期输出：

```text
=== 通过开发服务器调用图 ===
执行过的节点: greet -> compose
最终消息: 你好，LangGraph Server！ 这是你的第一个 LangGraph 工作流。
```

校验配置：

```powershell
scripts\langgraph.cmd validate
# Configuration file ...\langgraph.json is valid. (3 graphs found)
```

> `--no-reload` 关掉了文件热重载。开发时想改代码即生效可以去掉它；
> 但热重载会重启内嵌的 Go core 进程，在脚本化/后台运行时更容易出现短暂的连接失败，
> 因此这里默认关掉。

## 6. Windows 环境注意事项

这三处坑已在仓库里处理好，换机器重装时留意即可：

1. **GBK 编码**：`langgraph` CLI 的输出带 emoji，Windows 默认代码页 936 会抛
   `UnicodeEncodeError: 'gbk' codec can't encode character`。
   `scripts\langgraph.cmd` / `scripts\langgraph.ps1` 会自动设置 `PYTHONUTF8=1`；
   手工运行等价于先执行 `$env:PYTHONUTF8 = "1"`。
2. **colorama**：`langgraph dev` 在 Windows 上需要 `colorama`，否则 structlog 的
   `ConsoleRenderer` 会报 `SystemError`。已作为 dev 依赖写入 `pyproject.toml`。
3. **PowerShell 执行策略**：默认禁止运行 `.ps1`，所以首选 `.cmd` 包装；
   若坚持用 ps1，请 `powershell -ExecutionPolicy Bypass -File scripts\langgraph.ps1 validate`。

另外，程序内 `print` 中文时也做了 `sys.stdout.reconfigure(encoding="utf-8")`，避免控制台乱码。

## 7. Hello World 图是怎么工作的

`src/chipflow/hello.py` 里有三样核心东西：

1. **State**：`HelloState` 是节点之间共享的 `TypedDict`，含 `name` / `greeting` / `message` / `trace`。
2. **Node**：`greet` 和 `compose` 都是普通 Python 函数，接收当前状态、返回要合并进状态的字典。
3. **Edge**：`START → greet → compose → END` 显式声明执行顺序。

```python
builder = StateGraph(HelloState)
builder.add_node("greet", greet)
builder.add_node("compose", compose)
builder.add_edge(START, "greet")
builder.add_edge("greet", "compose")
builder.add_edge("compose", END)
graph = builder.compile()   # langgraph.json 通过 "hello" 这个名字引用它
```

后续 ChipFlow 的 G1–G14 人审门可以沿用同一套模式：
每个设计动作是一个节点，每条评审放行是一条边，人工确认用 `interrupt()` 实现。

## 8. 常用命令

```powershell
uv sync                                  # 安装/同步依赖
uv run chipflow-hello                    # 运行 Hello World
uv run chipflow-hello 小芯                # 传一个名字
uv run chipflow-agent                    # 运行 ReAct Agent（需 .env）
uv run chipflow-agent "北京天气？"         # 自定义问题
uv run chipflow-research                 # 联网检索（搜索 + 抓正文 + 引用）
uv run chipflow-research "问题内容"       # 自定义检索问题
uv run python scripts/check_deepseek.py  # 自检 DeepSeek 凭据
uv run pytest -q                         # 单元测试
uv run python scripts/smoke_test.py      # 经开发服务器调用图（需先起服务器）
scripts\langgraph.cmd validate           # 校验 langgraph.json
scripts\langgraph.cmd dev --no-browser --no-reload --port 2024
```
