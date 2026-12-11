"""节点 1：需求获取 + 数据手册 PDF 下载（纯脚本，不启 agent）。

输入：一句需求（可含 LCSC 编号）或显式 `--lcsc`。
产出：
    work/node1/<LCSC>/requirement.json   # 需求留档
    work/node1/<LCSC>/datasheet.pdf      # 数据手册
    work/node1/<LCSC>/meta.json          # 来源 URL / sha256 / 字节数

行为约定（来自评审已拍板的四条）：
    - 用户没给 LCSC 编号 → 用 `interrupt()` 追问，最多问 3 次；
    - 查无器件 / 页面没有 PDF → 明确报错退出；
    - 网络错误（超时 / 5xx）重试 1 次；
    - PDF 下载失败 → 程序退出并提示「PDF 下载失败」。

图：

    START → intake ─┬─(有 LCSC)→ END
                    └─(没有)   → ask_lcsc → intake  （追问后重试）
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from chipflow.workflow.datasheet import (
    Datasheet,
    DatasheetError,
    MissingLcscError,
    download_datasheet,
    extract_lcsc,
    normalize_lcsc,
)

MAX_LCSC_ATTEMPTS = 3
DEFAULT_WORK_DIR = Path("work") / "node1"

Downloader = Callable[[str, Path], Datasheet]


class Node1State(TypedDict, total=False):
    """节点 1 读写的 state；只放路径与结构化事实，不放 PDF 正文。"""

    requirement: str
    lcsc: str
    work_dir: str
    datasheet: dict
    requirement_path: str
    status: str
    lcsc_attempts: int
    error: str


# ---------------------------------------------------------------------------
# 节点实现
# ---------------------------------------------------------------------------
def _default_work_dir() -> Path:
    return Path(os.environ.get("CHIPFLOW_WORK_DIR") or DEFAULT_WORK_DIR)


def _write_requirement(path: Path, requirement: str, lcsc: str) -> None:
    payload = {
        "requirement": requirement,
        "lcsc": lcsc,
        "captured_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
    }
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def build_graph(
    *,
    downloader: Downloader | None = None,
    checkpointer: Any | None = None,
):
    """构建节点 1 的子图。

    `downloader` 是测试注入点；默认走真实网络（EasyEDA + LCSC + PDF）。
    `interrupt()` 需要 checkpointer，所以默认挂一个 InMemorySaver。
    """
    fetch = downloader or download_datasheet

    def intake(state: Node1State) -> dict[str, Any]:
        lcsc = normalize_lcsc(state.get("lcsc")) or extract_lcsc(
            state.get("requirement", "")
        )
        if lcsc is None:
            attempts = int(state.get("lcsc_attempts", 0))
            if attempts >= MAX_LCSC_ATTEMPTS:
                raise MissingLcscError(
                    f"连续 {MAX_LCSC_ATTEMPTS} 次没有提供可识别的 LCSC 编号，"
                    "节点 1 无法继续。请用 --lcsc Cxxxxxxx 指定器件。"
                )
            return {
                "status": "need_lcsc",
                "lcsc_attempts": attempts + 1,
                "error": "",
            }

        work_dir = Path(state.get("work_dir") or _default_work_dir())
        # 需求先留档：即使 PDF 下载失败，原始需求也不会丢。
        requirement_path = work_dir / lcsc / "requirement.json"
        requirement_path.parent.mkdir(parents=True, exist_ok=True)
        _write_requirement(
            requirement_path,
            requirement=state.get("requirement", "").strip(),
            lcsc=lcsc,
        )

        datasheet = fetch(lcsc, work_dir)
        return {
            "lcsc": lcsc,
            "datasheet": datasheet.as_dict(),
            "requirement_path": str(requirement_path),
            "status": "ok",
            "error": "",
        }

    def ask_lcsc(state: Node1State) -> dict[str, Any]:
        attempt = int(state.get("lcsc_attempts", 0))
        answer = interrupt(
            {
                "kind": "lcsc_required",
                "message": (
                    "没有从需求里识别到 LCSC 编号。"
                    "请回复器件编号（例如 C42376977）。"
                ),
                "attempt": attempt,
                "max_attempts": MAX_LCSC_ATTEMPTS,
            }
        )
        answer_text = str(answer or "").strip()
        # 把补充输入拼回需求文本，让 intake 只保留“从文本里提取 LCSC”一条路径。
        merged = "\n".join(
            part for part in (state.get("requirement", "").strip(), answer_text) if part
        )
        return {"requirement": merged, "lcsc": ""}

    def after_intake(state: Node1State) -> Literal["ask_lcsc", "__end__"]:
        return "ask_lcsc" if state.get("status") == "need_lcsc" else END

    builder = StateGraph(Node1State)
    builder.add_node("intake", intake)
    builder.add_node("ask_lcsc", ask_lcsc)
    builder.add_edge(START, "intake")
    builder.add_conditional_edges(
        "intake",
        after_intake,
        {"ask_lcsc": "ask_lcsc", END: END},
    )
    builder.add_edge("ask_lcsc", "intake")

    return builder.compile(checkpointer=checkpointer or InMemorySaver())


# 模块级图：`langgraph.json` 与 `langgraph dev` 通过这个变量发现它。
graph = build_graph()


# ---------------------------------------------------------------------------
# 命令行
# ---------------------------------------------------------------------------
def _format_bytes(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / 1024 / 1024:.2f} MB"
    if size >= 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size} B"


def _interrupt_payload(state: dict[str, Any]) -> dict[str, Any] | None:
    """取出本次中断的可读 payload（兼容 tuple / list 两种返回形态）。"""
    interrupts = state.get("__interrupt__")
    if not interrupts:
        return None
    first = interrupts[0] if isinstance(interrupts, (tuple, list)) else interrupts
    value = getattr(first, "value", first)
    return value if isinstance(value, dict) else {"message": str(value)}


def _run_cli(
    requirement: str,
    lcsc: str,
    work_dir: str,
    *,
    ask: Callable[[str], str] = input,
    out: Any = sys.stdout,
    err: Any = sys.stderr,
    node_graph: Any | None = None,
) -> int:
    """跑一次节点 1；中断时向用户追问 LCSC。返回进程退出码。"""
    state: dict[str, Any] = {
        "requirement": requirement,
        "lcsc": lcsc,
        "work_dir": work_dir,
    }
    config = {"configurable": {"thread_id": f"node1-{uuid.uuid4().hex[:8]}"}}
    graph_runner = node_graph or build_graph()

    while True:
        try:
            state = graph_runner.invoke(state, config)
        except MissingLcscError as exc:
            print(f"[节点1] 失败：{exc}", file=err)
            return 1
        except DatasheetError as exc:
            # PDF 下载失败是节点 1 的硬退出条件，提示语按约定写死。
            print(f"[节点1] PDF 下载失败：{exc}", file=err)
            return 1

        payload = _interrupt_payload(state)
        if payload is None:
            break

        print(payload.get("message", "请补充 LCSC 编号。"), file=out)
        try:
            answer = ask("LCSC 编号：")
        except (EOFError, KeyboardInterrupt):
            print("[节点1] 失败：没有收到 LCSC 编号。", file=err)
            return 1
        state = Command(resume=answer.strip())

    datasheet = state.get("datasheet") or {}
    print("[节点1] 需求已获取，数据手册已就绪：", file=out)
    print(f"  LCSC    {state.get('lcsc', '')}", file=out)
    print(f"  PDF     {datasheet.get('path', '')}", file=out)
    print(
        f"  大小    {_format_bytes(int(datasheet.get('bytes', 0)))}"
        f"（sha256 {str(datasheet.get('sha256', ''))[:12]}…）",
        file=out,
    )
    print(f"  需求档  {state.get('requirement_path', '')}", file=out)
    if datasheet.get("cached"):
        print("  缓存    命中（未联网）", file=out)
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(
        prog="chipflow-node1",
        description="节点 1：需求获取 + LCSC 数据手册 PDF 下载",
    )
    parser.add_argument("-r", "--requirement", default="", help="一句需求（可含 LCSC 编号）")
    parser.add_argument("-c", "--lcsc", default="", help="LCSC 编号，如 C42376977")
    parser.add_argument(
        "-w",
        "--work-dir",
        default="",
        help="产物目录；默认 work/node1（可用 CHIPFLOW_WORK_DIR 覆盖）",
    )
    args = parser.parse_args(argv)

    requirement = args.requirement.strip()
    lcsc = args.lcsc.strip()
    if not requirement and not lcsc:
        if not sys.stdin.isatty():
            print(
                "[节点1] 缺少输入：请用 --requirement 或 --lcsc 指定（非交互环境不追问）。",
                file=sys.stderr,
            )
            return 2
        requirement = input("请输入需求（一句话，可含 LCSC 编号）：").strip()

    work_dir = args.work_dir or str(_default_work_dir())
    return _run_cli(requirement, lcsc, work_dir)


if __name__ == "__main__":
    raise SystemExit(main())
