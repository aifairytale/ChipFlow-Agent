"""连通性烟雾测试：通过 LangGraph SDK 调用运行中的开发服务器。

先启动服务器：
    .\\scripts\\langgraph.ps1 dev --no-browser --port 2024

再执行：
    uv run python scripts/smoke_test.py
"""

from __future__ import annotations

import asyncio
import sys

from langgraph_sdk import get_client

BASE_URL = "http://127.0.0.1:2024"
GRAPH_NAME = "hello"


async def main() -> int:
    client = get_client(url=BASE_URL)

    # 未传 graph_id 时，服务器通常只注册了一个图，SDK 会自动选择；
    # 这里显式指定，避免环境差异。
    result = await client.runs.wait(
        None,
        GRAPH_NAME,
        input={"name": "LangGraph Server"},
    )

    print("=== 通过开发服务器调用图 ===")
    print(f"执行过的节点: {' -> '.join(result['trace'])}")
    print(f"最终消息: {result['message']}")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(asyncio.run(main()))
