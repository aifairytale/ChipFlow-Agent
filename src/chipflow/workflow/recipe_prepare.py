"""节点 3 的 recipe 目录预生成（纯脚本，不调模型）。

`docs/node3-recipe-selection.md` 4.2 节：agent 只读结构化目录，不自己跑 shell，
所以由 Python 调 `easyeda-eprj3-skill/scripts/recipe.js list --json`，把 20 个
recipe 的 name/parts/nets/params/blocks/deviceClass 落成 `recipe_catalog.json`。

体积控制：只保留 list 级摘要 + 默认参数，不塞完整 recipe JSON（4.4 节）。
生成失败（skill 缺失 / node 不可用 / recipe 为空）→ 节点 3 直接失败，不猜 recipe。
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_TIMEOUT_SECONDS = 60
LIST_SCRIPT = Path("scripts") / "recipe.js"


class RecipePrepareError(RuntimeError):
    """recipe 目录无法生成（skill 缺失、node 失败、输出不可解析）。"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def skill_dir() -> Path:
    """EasyEDA eprj3 skill 目录；可用 `CHIPFLOW_EPRJ3_SKILL` 覆盖。"""
    override = os.environ.get("CHIPFLOW_EPRJ3_SKILL")
    if override:
        return Path(override).expanduser().resolve()
    # src/chipflow/workflow/recipe_prepare.py -> 仓库根
    return Path(__file__).resolve().parents[3] / "easyeda-eprj3-skill"


def _run_recipe_list(base: Path, timeout: int) -> str:
    """跑 `node scripts/recipe.js list --json`，返回 stdout 文本。

    与节点 2 的 `read_local_pins` 相同：写临时文件而不是 PIPE，避免 Windows
    下 GUI/CLI 子进程继承管道句柄导致父进程一直等。
    """
    script = base / LIST_SCRIPT
    if not script.is_file():
        raise RecipePrepareError(f"找不到 recipe 脚本：{script}")

    with tempfile.TemporaryDirectory(prefix="chipflow-recipes-") as tmp:
        stdout_path = Path(tmp) / "stdout.json"
        stderr_path = Path(tmp) / "stderr.txt"
        try:
            with stdout_path.open("wb") as stdout_handle, stderr_path.open(
                "wb"
            ) as stderr_handle:
                result = subprocess.run(
                    ["node", str(LIST_SCRIPT), "list", "--json"],
                    cwd=str(base),
                    stdout=stdout_handle,
                    stderr=stderr_handle,
                    timeout=timeout,
                )
            stdout = stdout_path.read_text(encoding="utf-8", errors="replace")
            stderr = stderr_path.read_text(encoding="utf-8", errors="replace")
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RecipePrepareError(f"recipe.js list 执行失败：{exc}") from exc

    if result.returncode != 0:
        meaningful = "\n".join(
            line
            for line in (stderr or "").splitlines()
            if "UNDICI-EHPA" not in line and "--trace-warnings" not in line
        ).strip()
        raise RecipePrepareError(
            "recipe.js list 返回非零退出码 "
            f"{result.returncode}：{meaningful or stdout.strip()[:300]}"
        )
    return stdout


def _normalize_recipe(raw: dict[str, Any]) -> dict[str, Any]:
    """只保留 agent 选型需要的字段，并统一类型。"""
    name = str(raw.get("name") or "").strip()
    if not name:
        raise RecipePrepareError("recipe.js 输出里有缺少 name 的条目。")
    params = raw.get("params") or {}
    if not isinstance(params, dict):
        params = {}
    return {
        "name": name,
        "title": str(raw.get("title") or name),
        "type": raw.get("type"),
        "device_class": raw.get("deviceClass"),
        "block_count": int(raw.get("blockCount") or len(raw.get("blocks") or [])),
        "blocks": [str(item) for item in (raw.get("blocks") or [])],
        "parts": [str(item) for item in (raw.get("parts") or [])],
        "nets": [str(item) for item in (raw.get("nets") or [])],
        "params": {str(key): str(value) for key, value in params.items()},
        "board": raw.get("board"),
    }


def build_catalog(
    destination: str | Path,
    *,
    base: str | Path | None = None,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """生成并落盘 `recipe_catalog.json`，返回目录内容。"""
    root = Path(base) if base else skill_dir()
    stdout = _run_recipe_list(root, timeout)
    try:
        rows = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise RecipePrepareError(
            "recipe.js list 输出不是 JSON：" + stdout.strip()[:300]
        ) from exc
    if not isinstance(rows, list) or not rows:
        raise RecipePrepareError("recipe 目录为空：recipe/ 下没有可用模板。")

    recipes = [_normalize_recipe(row) for row in rows if isinstance(row, dict)]
    if not recipes:
        raise RecipePrepareError("recipe.js list 没有返回任何可用条目。")

    names = [item["name"] for item in recipes]
    if len(names) != len(set(names)):
        raise RecipePrepareError("recipe 目录里有重名模板。" + ", ".join(names))

    catalog = {
        "generated_at": _now_iso(),
        "skill_dir": str(root),
        "recipe_count": len(recipes),
        "recipes": recipes,
    }
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    tmp.replace(path)
    return catalog
