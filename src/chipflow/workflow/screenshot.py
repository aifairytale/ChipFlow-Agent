"""原理图截图（纯脚本）：节点 5 与节点 6 共用的 `eda.js screenshot` 封装。

- 调用 easyeda-eprj3-skill 的 `scripts/eda.js screenshot`，需要 EasyEDA Pro 客户端在线；
- 每次尝试都清空输出目录，避免把上一次的部分截图当成本次证据；
- 客户端瞬时失败重试 1 次（首次 + 重试）；子进程输出写临时文件，避免 Windows 管道句柄问题。
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

LOGGER = logging.getLogger("chipflow.screenshot")

SCREENSHOT_TIMEOUT_SECONDS = 300
SCREENSHOT_ATTEMPTS = 2  # 首次 + 客户端瞬时故障重试 1 次

# screenshoter(project_dir, screenshot_dir, base) -> ScreenshotRun
Screenshoter = Callable[[Path, Path, Path], "ScreenshotRun"]


class ScreenshotError(RuntimeError):
    """截图命令无法执行 / 工程目录不存在。"""


@dataclass(slots=True)
class ScreenshotRun:
    returncode: int
    stdout: str
    stderr: str
    files: list[str]
    attempts: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "returncode": self.returncode,
            "attempts": self.attempts,
            "stdout_tail": self.stdout,
            "stderr_tail": self.stderr,
            "files": list(self.files),
            "error": (
                ""
                if self.returncode == 0 and self.files
                else f"截图失败（退出码 {self.returncode}，{self.attempts} 次尝试）："
                f"{self.stderr or self.stdout or '没有产出 PNG'}"
            ),
        }


def _tail(text: str, limit: int = 4000) -> str:
    text = (text or "").strip()
    return text[-limit:] if len(text) > limit else text


def run_screenshot(
    project_dir: Path,
    screenshot_dir: Path,
    base: Path,
    *,
    timeout: int = SCREENSHOT_TIMEOUT_SECONDS,
) -> ScreenshotRun:
    """调 `eda.js screenshot`；客户端瞬时失败重试 1 次。"""
    root = Path(base)
    script = root / "scripts" / "eda.js"
    if not script.is_file():
        raise ScreenshotError(f"找不到 eda.js：{script}")
    if not Path(project_dir).is_dir():
        raise ScreenshotError(f"工程目录不存在：{project_dir}")

    command = [
        "node",
        "scripts/eda.js",
        "screenshot",
        "--dir",
        str(Path(project_dir).resolve()),
        "--out",
        str(Path(screenshot_dir).resolve()),
    ]
    stdout = ""
    stderr = ""
    result: subprocess.CompletedProcess | None = None
    attempts_used = 0

    for attempt in range(1, SCREENSHOT_ATTEMPTS + 1):
        attempts_used = attempt
        # 每次尝试都清空输出目录，避免把上一次的部分截图当成本次证据。
        if Path(screenshot_dir).exists():
            shutil.rmtree(screenshot_dir)
        Path(screenshot_dir).mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="chipflow-screenshot-") as tmp:
            stdout_path = Path(tmp) / "stdout.txt"
            stderr_path = Path(tmp) / "stderr.txt"
            try:
                with stdout_path.open("wb") as stdout_handle, stderr_path.open(
                    "wb"
                ) as stderr_handle:
                    result = subprocess.run(
                        command,
                        cwd=str(root),
                        stdout=stdout_handle,
                        stderr=stderr_handle,
                        timeout=timeout,
                    )
                stdout = stdout_path.read_text(encoding="utf-8", errors="replace")
                stderr = stderr_path.read_text(encoding="utf-8", errors="replace")
            except subprocess.TimeoutExpired:
                stderr = f"eda.js screenshot 超时（>{timeout}s）"
                continue
            except OSError as exc:
                raise ScreenshotError(f"eda.js screenshot 执行失败：{exc}") from exc

        if result.returncode == 0:
            break
        LOGGER.warning(
            "截图第 %d 次失败：%s", attempt, _tail(stderr, 1000)
        )

    files = sorted(
        str(path.resolve())
        for path in Path(screenshot_dir).rglob("*")
        if path.suffix.lower() in {".png", ".jpg", ".jpeg"}
    )
    returncode = result.returncode if result is not None else 1
    return ScreenshotRun(
        returncode=returncode,
        stdout=_tail(stdout),
        stderr=_tail(stderr),
        files=files,
        attempts=attempts_used,
    )
