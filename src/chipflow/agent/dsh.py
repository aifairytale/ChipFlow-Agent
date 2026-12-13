"""把 DSH Agent 接进 ChipFlow 节点的统一封装。

只做三件事：
1. 把仓库里的 `dsh/profiles/<name>/` 物化到 `$DSH_HOME/profiles/<name>/`；
2. 按环境变量创建一次性的 `DeepSeekHarness`（Windows 下把运行时 home 指进项目内）；
3. 跑一轮、取 `final_response`、`close()`。

节点代码不直接依赖 SDK 的细节；测试可以注入假的 runner。
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from deepseek_harness import DeepSeekHarness

# 节点 2 只读文本 + 看图，输出走 final_response；节点 3 只读材料选 recipe。
DEFAULT_PROFILE = "node2"
DEFAULT_MAX_TOKENS = 12288
DEFAULT_INITIALIZE_TIMEOUT = 120.0
DEFAULT_REQUEST_TIMEOUT = 300.0


class DshError(RuntimeError):
    """DSH 配置 / 运行时错误（可读信息交给 CLI 打印）。"""


class ProfileNotFoundError(DshError):
    """仓库里没有对应的 dsh profile。"""


@dataclass(slots=True)
class DshSettings:
    provider: str = "deepseek-official"
    model: str = "deepseek-chat"
    reasoning_effort: str | None = None
    max_tokens: int | None = DEFAULT_MAX_TOKENS
    profile: str = DEFAULT_PROFILE
    dsh_home: str = ""
    base_url: str | None = None
    api_key: str | None = None
    system_prompt: str = ""
    initialize_timeout_seconds: float = DEFAULT_INITIALIZE_TIMEOUT
    request_timeout_seconds: float = DEFAULT_REQUEST_TIMEOUT


def project_root() -> Path:
    """仓库根目录（本文件位于 src/chipflow/agent/dsh.py）。"""
    return Path(__file__).resolve().parents[3]


def profiles_root() -> Path:
    """profile 源目录；可用 `CHIPFLOW_PROFILES_DIR` 覆盖（打包后可指向别处）。"""
    override = os.environ.get("CHIPFLOW_PROFILES_DIR")
    if override:
        return Path(override).expanduser().resolve()
    return project_root() / "dsh" / "profiles"


def _resolve_base_url(raw: str | None) -> str | None:
    """把 OpenAI 兼容端点规范成 DSH 需要的 Messages 端点。"""
    if not raw:
        return None
    base = raw.rstrip("/")
    if base in {"https://api.deepseek.com", "http://api.deepseek.com"}:
        return base + "/anthropic"
    return base


def default_dsh_home() -> Path:
    raw = os.environ.get("CHIPFLOW_DSH_HOME") or os.environ.get("DSH_HOME_DIR")
    if raw:
        return Path(raw).expanduser().resolve()
    return project_root() / ".dsh-home"


def ensure_profile(profile: str, dsh_home: str | Path) -> Path:
    """把仓库里的 profile 复制到 DSH home，返回目标目录。

    每次运行都覆盖配置文件（agent 运行时可能往 profile 目录里写 node_modules），
    但只覆盖我们管理的文件，不删除运行时产物。
    """
    source = profiles_root() / profile
    if not source.is_dir():
        raise ProfileNotFoundError(f"找不到 dsh profile：{source}")
    target = Path(dsh_home).expanduser().resolve() / "profiles" / profile
    target.mkdir(parents=True, exist_ok=True)
    for item in source.iterdir():
        if not item.is_file():
            continue
        destination = target / item.name
        if destination.is_file() and destination.read_bytes() == item.read_bytes():
            continue
        shutil.copy2(item, destination)
    return target


def _runtime_env(settings: DshSettings) -> dict[str, str]:
    """Windows 下把运行时 home 指进项目内，绕开 %USERPROFILE% 下的权限问题。"""
    env: dict[str, str] = {}
    if os.name == "nt":
        home = Path(settings.dsh_home).expanduser().resolve() / "runtime-home"
        home.mkdir(parents=True, exist_ok=True)
        env.update(
            {
                "USERPROFILE": str(home),
                "HOME": str(home),
                "HOMEDRIVE": home.drive,
                "HOMEPATH": str(home)[2:],
            }
        )
    if settings.system_prompt:
        env["DSH_SYSTEM_PROMPT"] = settings.system_prompt
    return env


def load_settings(
    *,
    profile: str = DEFAULT_PROFILE,
    dsh_home: str | Path | None = None,
) -> DshSettings:
    """从环境变量 / `.env` 读取配置；缺 API key 时给出明确错误。"""
    try:
        from dotenv import load_dotenv
    except ImportError:  # pragma: no cover - python-dotenv 是项目依赖
        load_dotenv = None  # type: ignore[assignment]
    if load_dotenv is not None:
        root = project_root()
        load_dotenv(root / ".env")
        load_dotenv(root.parent / ".env")

    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        raise DshError(
            "缺少 DEEPSEEK_API_KEY：请在仓库根目录 .env 中配置后再运行节点 2。"
        )

    raw_max_tokens = os.environ.get("CHIPFLOW_MAX_TOKENS") or os.environ.get(
        "DSH_MAX_TOKENS"
    )
    model = (
        os.environ.get("CHIPFLOW_MODEL")
        or os.environ.get("DSH_MODEL")
        or os.environ.get("DEEPSEEK_MODEL")
        or "deepseek-chat"
    )
    resolved_home = (
        Path(dsh_home).expanduser().resolve()
        if dsh_home is not None
        else default_dsh_home()
    )
    return DshSettings(
        provider=os.environ.get("CHIPFLOW_PROVIDER")
        or os.environ.get("DSH_PROVIDER", "deepseek-official"),
        model=model,
        reasoning_effort=os.environ.get("CHIPFLOW_REASONING_EFFORT")
        or os.environ.get("DSH_REASONING_EFFORT"),
        max_tokens=int(raw_max_tokens) if raw_max_tokens else DEFAULT_MAX_TOKENS,
        profile=os.environ.get("CHIPFLOW_PROFILE") or profile,
        dsh_home=str(resolved_home),
        base_url=_resolve_base_url(
            os.environ.get("CHIPFLOW_BASE_URL")
            or os.environ.get("DSH_BASE_URL")
            or os.environ.get("DEEPSEEK_BASE_URL")
        ),
        api_key=api_key,
        initialize_timeout_seconds=float(
            os.environ.get("CHIPFLOW_INIT_TIMEOUT", DEFAULT_INITIALIZE_TIMEOUT)
        ),
        request_timeout_seconds=float(
            os.environ.get("CHIPFLOW_REQUEST_TIMEOUT", DEFAULT_REQUEST_TIMEOUT)
        ),
    )


def create_harness(settings: DshSettings, *, work_dir: str | Path) -> DeepSeekHarness:
    """创建一次性的 DSH 运行时句柄（懒启动，close() 回收）。"""
    ensure_profile(settings.profile, settings.dsh_home)
    return DeepSeekHarness(
        provider=settings.provider,
        model=settings.model,
        reasoning_effort=settings.reasoning_effort,
        max_tokens=settings.max_tokens,
        cwd=str(Path(work_dir).resolve()),
        dsh_home=str(Path(settings.dsh_home).resolve()),
        profile=settings.profile,
        base_url=settings.base_url,
        api_key=settings.api_key,
        env=_runtime_env(settings),
        initialize_timeout_seconds=settings.initialize_timeout_seconds,
        request_timeout_seconds=settings.request_timeout_seconds,
    )


def run_agent_turn(
    system_prompt: str,
    user_prompt: str,
    work_dir: str | Path,
    *,
    settings: DshSettings | None = None,
) -> str:
    """跑一轮 agent，返回最终文本。

    每次节点调用创建并关闭一个 harness；不跨节点复用进程，避免会话串味。
    """
    settings = settings or load_settings()
    settings.system_prompt = system_prompt
    harness = create_harness(settings, work_dir=work_dir)
    try:
        result = harness.run(user_prompt)
        return result.final_response
    finally:
        harness.close()


def probe_config(settings: DshSettings) -> str:
    """返回运行时的 `--dump-config` 文本，供 profile 校验使用。"""
    from deepseek_harness_runtime import resolve_bundled_launch_args

    ensure_profile(settings.profile, settings.dsh_home)
    base = resolve_bundled_launch_args()
    import subprocess

    env = os.environ.copy()
    env["DSH_HOME"] = str(Path(settings.dsh_home).resolve())
    env.update(_runtime_env(settings))
    result = subprocess.run(
        [*base, "--profile", settings.profile, "--dump-config"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=120,
    )
    if result.returncode != 0:
        raise DshError(
            f"dsh --dump-config 失败（{result.returncode}）：{result.stderr.strip()}"
        )
    return result.stdout


def settings_summary(settings: DshSettings) -> dict[str, Any]:
    """给 extraction_report 记录用的非敏感配置。"""
    return {
        "provider": settings.provider,
        "model": settings.model,
        "reasoning_effort": settings.reasoning_effort,
        "profile": settings.profile,
        "max_tokens": settings.max_tokens,
    }
