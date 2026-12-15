"""Standalone Codex SDK turn runner.

This file is executed by the local Codex virtualenv's Python (the one that has
``openai_codex`` installed).  The main ChipFlow process sends one JSON request
on stdin and reads one JSON response from stdout:

    {"cwd": ..., "model": ..., "reasoning_effort": ...,
     "system_prompt": ..., "user_prompt": ...,
     "sandbox": "workspace-write", "approval_mode": "deny_all",
     "proxy_env": {...}}

The helper deliberately imports nothing from the ``chipflow`` package so it can
run in the separate Codex virtualenv.
"""

from __future__ import annotations

import json
import os
import sys
import time
import traceback
from typing import Any


def _emit(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False))
    sys.stdout.flush()


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    started = time.perf_counter()
    try:
        request = json.loads(sys.stdin.read() or "{}")
        from openai_codex import (
            ApprovalMode,
            Codex,
            CodexConfig,
            Sandbox,
            __version__ as sdk_version,
        )

        cwd = str(request["cwd"])
        model = str(request["model"])
        effort = str(request.get("reasoning_effort") or "medium")
        proxy_env = {
            str(key): str(value)
            for key, value in (request.get("proxy_env") or {}).items()
        }

        sandbox_name = str(request.get("sandbox") or "workspace-write").strip().lower()
        sandboxes = {
            "read-only": Sandbox.read_only,
            "workspace-write": Sandbox.workspace_write,
            "full-access": Sandbox.full_access,
        }
        if sandbox_name not in sandboxes:
            raise ValueError(
                "sandbox 只能是 read-only / workspace-write / full-access："
                + sandbox_name
            )
        sandbox = sandboxes[sandbox_name]
        approval = ApprovalMode(str(request.get("approval_mode") or "deny_all"))

        init_started = time.perf_counter()
        with Codex(config=CodexConfig(cwd=cwd, env=proxy_env or None)) as codex:
            init_seconds = time.perf_counter() - init_started
            runtime = (
                codex.metadata.model_dump(mode="json")
                if getattr(codex, "metadata", None) is not None
                else None
            )
            thread = codex.thread_start(
                model=model,
                cwd=cwd,
                sandbox=sandbox,
                approval_mode=approval,
                developer_instructions=str(request.get("system_prompt") or "") or None,
            )
            turn_started = time.perf_counter()
            turn = thread.run(
                str(request.get("user_prompt") or ""),
                effort=effort,
            )
            turn_wall_seconds = time.perf_counter() - turn_started

            _emit(
                {
                    "ok": True,
                    "sdk_version": sdk_version,
                    "runtime": runtime,
                    "thread_id": thread.id,
                    "turn_id": getattr(turn, "id", None),
                    "turn_status": str(getattr(turn.status, "value", turn.status)),
                    "response": turn.final_response,
                    "usage": (
                        turn.usage.model_dump(mode="json")
                        if turn.usage is not None
                        else None
                    ),
                    "item_count": len(turn.items),
                    "turn_duration_ms": getattr(turn, "duration_ms", None),
                    "init_seconds": round(init_seconds, 3),
                    "turn_wall_seconds": round(turn_wall_seconds, 3),
                    "total_seconds": round(time.perf_counter() - started, 3),
                }
            )
        return 0
    except Exception as exc:  # noqa: BLE001 - report any runtime failure as JSON
        _emit(
            {
                "ok": False,
                "error_type": type(exc).__name__,
                "error": str(exc),
                "traceback": traceback.format_exc()[-4000:],
            }
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
