"""检查 DeepSeek 凭据与网络连通性。

用法：
    uv run python scripts/check_deepseek.py

它做三件事：加载 .env、打印配置（不泄露完整 Key）、发一次最小对话请求。
"""

from __future__ import annotations

import os
import sys

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI

load_dotenv()


def mask(secret: str | None) -> str:
    if not secret:
        return "<未设置>"
    return f"{secret[:6]}...{secret[-4:]}（{len(secret)} 位）"


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    api_key = os.getenv("DEEPSEEK_API_KEY")
    base_url = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    model = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")

    print("=== DeepSeek 配置检查 ===")
    print(f"DEEPSEEK_API_KEY : {mask(api_key)}")
    print(f"DEEPSEEK_BASE_URL: {base_url}")
    print(f"DEEPSEEK_MODEL   : {model}")

    if not api_key:
        print("\n[FAIL] 没有读到 DEEPSEEK_API_KEY，请检查 .env")
        return 1

    llm = ChatOpenAI(
        model=model,
        api_key=api_key,
        base_url=base_url,
        temperature=0,
        timeout=30,
        max_retries=1,
    )

    try:
        reply = llm.invoke("只回复两个字：你好")
    except Exception as exc:  # noqa: BLE001 - 这里就是要展示原始错误
        print(f"\n[FAIL] 请求失败: {type(exc).__name__}: {exc}")
        return 1

    print("\n=== 连通性测试 ===")
    print(f"模型回复: {reply.content}")
    print(f"消耗 tokens: {reply.usage_metadata}")
    print("\n[OK] DeepSeek 接口可用")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
