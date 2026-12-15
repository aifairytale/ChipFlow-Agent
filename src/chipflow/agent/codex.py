"""Codex Agent 运行器（节点 4 绘图可选）。

使用本机 ``Desktop\\codex\\.venv`` 里的 ``openai_codex`` SDK（自带 codex CLI），
显式走本地 7890 代理；主进程不依赖 ``openai_codex``，由子进程
``codex_turn.py`` 在 Codex 虚拟环境里执行一轮 agent turn。

与 ``chipflow.agent.dsh`` 的 runner 契约一致：
``runner(system_prompt, user_prompt, work_dir) -> 最终文本``；另可选写出
``codex_turn.json`` 供节点 4 记录 thread/usage/耗时等证据。
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_CODEX_PYTHON = r"C:\Users\Administrator\Desktop\codex\.venv\Scripts\python.exe"
DEFAULT_CODEX_MODEL = "gpt-6.3-astra"
DEFAULT_CODEX_REASONING_EFFORT = "medium"
DEFAULT_CODEX_PROXY = "http://127.0.0.1:7890"
DEFAULT_CODEX_NO_PROXY = "localhost,127.0.0.1,::1"
DEFAULT_CODEX_SANDBOX = "workspace-write"
DEFAULT_CODEX_APPROVAL_MODE = "deny_all"
DEFAULT_TIMEOUT_SECONDS: float | None = None


class CodexError(RuntimeError):
    """Codex 配置 / 运行错误（可读信息交给节点 4 记录）。"""


@dataclass(slots=True)
class CodexSettings:
    model: str = DEFAULT_CODEX_MODEL
    reasoning_effort: str = DEFAULT_CODEX_REASONING_EFFORT
    python_executable: str = DEFAULT_CODEX_PYTHON
    proxy_url: str = DEFAULT_CODEX_PROXY
    no_proxy: str = DEFAULT_CODEX_NO_PROXY
    timeout_seconds: float | None = DEFAULT_TIMEOUT_SECONDS
    sandbox: str = DEFAULT_CODEX_SANDBOX
    approval_mode: str = DEFAULT_CODEX_APPROVAL_MODE


def codex_helper_path() -> Path:
    return Path(__file__).resolve().with_name("codex_turn.py")


def proxy_env(settings: CodexSettings) -> dict[str, str]:
    """子进程显式代理环境（大小写都写，避免继承当前 shell 的空/旧代理）。"""
    proxy = settings.proxy_url
    return {
        "HTTP_PROXY": proxy,
        "HTTPS_PROXY": proxy,
        "ALL_PROXY": proxy,
        "http_proxy": proxy,
        "https_proxy": proxy,
        "all_proxy": proxy,
        "NO_PROXY": settings.no_proxy,
        "no_proxy": settings.no_proxy,
    }


def load_settings() -> CodexSettings:
    """读取 Codex runner 配置；默认值即任务要求（gpt-6.3-astra / medium / 7890）。"""
    raw_timeout = os.environ.get("CHIPFLOW_CODEX_TIMEOUT")
    return CodexSettings(
        model=(
            os.environ.get("CHIPFLOW_CODEX_MODEL")
            or os.environ.get("CODEX_MODEL")
            or DEFAULT_CODEX_MODEL
        ),
        reasoning_effort=(
            os.environ.get("CHIPFLOW_CODEX_REASONING_EFFORT")
            or os.environ.get("CODEX_REASONING_EFFORT")
            or DEFAULT_CODEX_REASONING_EFFORT
        ),
        python_executable=(
            os.environ.get("CHIPFLOW_CODEX_PYTHON")
            or os.environ.get("CODEX_PYTHON")
            or DEFAULT_CODEX_PYTHON
        ),
        proxy_url=(
            os.environ.get("CHIPFLOW_CODEX_PROXY")
            or DEFAULT_CODEX_PROXY
        ),
        no_proxy=os.environ.get("CHIPFLOW_CODEX_NO_PROXY") or DEFAULT_CODEX_NO_PROXY,
        timeout_seconds=float(raw_timeout) if raw_timeout else DEFAULT_TIMEOUT_SECONDS,
    )


def settings_summary(settings: CodexSettings) -> dict[str, Any]:
    """给 geometry_report 记录的非敏感配置。"""
    return {
        "backend": "codex",
        "model": settings.model,
        "reasoning_effort": settings.reasoning_effort,
        "python": settings.python_executable,
        "proxy": settings.proxy_url,
        "sandbox": settings.sandbox,
        "approval_mode": settings.approval_mode,
        "sdk": "openai_codex (bundled codex CLI)",
    }


def _parse_helper_payload(stdout: str) -> dict[str, Any]:
    text = (stdout or "").strip()
    if not text:
        return {}
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        start = text.rfind("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            try:
                payload = json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                return {}
        else:
            return {}
    return payload if isinstance(payload, dict) else {}


def run_agent_turn(
    system_prompt: str,
    user_prompt: str,
    work_dir: str | Path,
    *,
    settings: CodexSettings | None = None,
    result_path: str | Path | None = None,
) -> str:
    """在 Codex 虚拟环境中跑一轮 agent，返回最终文本。

    Codex 直接读写 ``work_dir``（workspace-write 沙箱、无人审 deny_all）；
    ``system_prompt`` 作为 developer instructions，``user_prompt`` 作为本轮输入。
    """
    settings = settings or load_settings()
    cwd = Path(work_dir).expanduser().resolve()
    cwd.mkdir(parents=True, exist_ok=True)
    python = Path(settings.python_executable).expanduser()
    if not python.is_file():
        raise CodexError(
            f"找不到 Codex Python：{python}（请检查 CHIPFLOW_CODEX_PYTHON 或安装路径）"
        )
    helper = codex_helper_path()
    if not helper.is_file():
        raise CodexError(f"找不到 Codex helper 脚本：{helper}")

    request = {
        "cwd": str(cwd),
        "model": settings.model,
        "reasoning_effort": settings.reasoning_effort,
        "system_prompt": system_prompt,
        "user_prompt": user_prompt,
        "sandbox": settings.sandbox,
        "approval_mode": settings.approval_mode,
        "proxy_env": proxy_env(settings),
    }
    env = os.environ.copy()
    env.update(proxy_env(settings))
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    try:
        completed = subprocess.run(
            [str(python), str(helper)],
            input=json.dumps(request, ensure_ascii=False),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(cwd),
            env=env,
            timeout=settings.timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise CodexError(
            f"Codex 调用超时（上限 {settings.timeout_seconds:g}s）。"
        ) from exc
    except OSError as exc:
        raise CodexError(f"无法启动 Codex SDK：{exc}") from exc

    payload = _parse_helper_payload(completed.stdout)
    if completed.returncode != 0 or not payload.get("ok"):
        detail = str(payload.get("error") or "").strip()
        if not detail:
            detail = (completed.stderr or "").strip()[-2000:]
        if not detail:
            detail = f"退出码 {completed.returncode}"
        raise CodexError(f"Codex 调用失败：{detail}")

    record = {
        **payload,
        "settings": settings_summary(settings),
    }
    if result_path is not None:
        try:
            target = Path(result_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            pass
    return str(payload.get("response") or "")
