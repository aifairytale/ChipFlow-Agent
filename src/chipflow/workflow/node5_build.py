"""节点 5：`build.js` 构建门禁（纯脚本，不使用 Agent）。

与 `docs/ChipFlow-开发计划.md` 3.6 / R3 一致：

    node5_build(state):
      1. 读节点 4 的 design.json（必须含 sch 几何）
      2. 对本次尝试新建目录，跑 build.js（--schematic-only）
      3. 从 --report 读四组门禁：validate / ERC / intent / lint-layout
      4. 评分 score = max(0, 100 − Σ 权重)；error 恒为 0
      5. 只允许重试一次：第 1 次失败（或首次通过后节点 4 视觉自检发现需局部修补）
         产出 findings 与局部修补建议（并附截图）回节点 4；
         第 2 次不再要求 lint 分数，只要没有 error 就通过，否则举手交人

边界：
- 本节点不做任何半自动修复，也不改 design.json；视觉自检与局部修补统一由节点 4 完成。
- 每次构建都新建 `attempt_<n>/` 与 `build_attempt_<n>.json`，旧结果不得当作本次证据。
- 只构建原理图（`--schematic-only`）；当前 DCDC 链路不绘制 PCB。
- 阈值：第 1 次要求 lint 100 分；第 2 次不再要求 lint 分数（threshold=0），
  validate / ERC / intent / lint / audit / schDrc 的 error 仍必须为 0。
- 图面文字：构建后统一修补 `.esch2`，器件只显示器件值（无值不显示），隐藏网络名。
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, TypedDict

from langgraph.graph import END, START, StateGraph

from chipflow.workflow import datasheet as node1_datasheet
from chipflow.workflow.recipe_prepare import skill_dir
from chipflow.workflow.screenshot import (
    ScreenshotError,
    Screenshoter,
    run_screenshot,
)

LOGGER = logging.getLogger("chipflow.node5")

DEFAULT_DESIGN_ROOT = Path("work") / "node4"
DEFAULT_OUTPUT_ROOT = Path("work") / "node5"
MAX_ATTEMPTS = 2  # 首次 + 仅允许重试 1 次
FULL_SCORE = 100
RELAXED_SCORE = 0  # 第二次起不再要求 lint 分数，只要求没有 error
RELAX_SCORE_FROM_ATTEMPT = 2
BUILD_TIMEOUT_SECONDS = 600
MAX_SUGGESTIONS = 20

# runner(design_path, project_dir, report_path, base) -> BuildRun
BuildRunner = Callable[[Path, Path, Path, Path], "BuildRun"]


class Node5Error(RuntimeError):
    """节点 5 的可读错误基类。"""


class InputError(Node5Error):
    """节点 4 产物缺失 / 不是含几何的 design.json。"""


class BuildError(Node5Error):
    """build.js 本身无法执行（skill / node / 超时）。"""


@dataclass(slots=True)
class BuildRun:
    """一次 build.js 调用的原始结果。"""

    returncode: int
    stdout: str
    stderr: str
    report_path: Path


class Node5State(TypedDict, total=False):
    """节点 5 读写的 state；不覆盖节点 4 的字段。"""

    lcsc: str
    design_path: str
    design_root: str
    design: dict
    out_dir: str
    attempt: int
    build_report: dict
    status: str
    error: str


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _write_json(path: Path, payload: dict[str, Any] | list[Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    tmp.replace(path)


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise InputError(f"读不了 JSON：{path}（{exc}）") from exc
    if not isinstance(value, dict):
        raise InputError(f"JSON 顶层不是对象：{path}")
    return value


def _tail(text: str, limit: int = 4000) -> str:
    text = (text or "").strip()
    return text[-limit:] if len(text) > limit else text


def threshold_for(attempt: int) -> int:
    """第 1 次按 100 分；第 2 次（唯一一次重试）不再要求 lint 分数（threshold=0）。"""
    return RELAXED_SCORE if attempt >= RELAX_SCORE_FROM_ATTEMPT else FULL_SCORE


def _attempt_number(path: Path) -> int | None:
    match = re.fullmatch(r"build_attempt_(\d+)\.json", path.name)
    return int(match.group(1)) if match else None


def next_attempt(out_dir: Path) -> int:
    """已有构建报告数 + 1；同一设计最多 MAX_ATTEMPTS 次构建。"""
    numbers = [
        number
        for path in Path(out_dir).glob("build_attempt_*.json")
        if (number := _attempt_number(path)) is not None
    ]
    return (max(numbers) + 1) if numbers else 1


# ---------------------------------------------------------------------------
# 图面文字规则：器件只显示值（无值不显示），隐藏网络名
# ---------------------------------------------------------------------------
def _display_values(design: dict[str, Any]) -> dict[str, str]:
    values: dict[str, str] = {}
    for part in design.get("parts") or []:
        if not isinstance(part, dict) or not part.get("id"):
            continue
        raw = part.get("value")
        values[str(part["id"])] = str(raw).strip() if raw is not None else ""
    return values


def _format_esch_record(head: dict[str, Any], body: dict[str, Any]) -> str:
    body_text = (
        json.dumps(body, ensure_ascii=False, separators=(",", ":")) if body else ""
    )
    return (
        json.dumps(head, ensure_ascii=False, separators=(",", ":"))
        + "||"
        + body_text
        + "|"
    )


def _patch_esch_display(path: Path, values: dict[str, str]) -> bool:
    """按图面规则修补一个 .esch2 文件；返回是否有改动。"""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    parsed: list[tuple[str, dict[str, Any] | None, dict[str, Any] | None]] = []
    components: set[str] = set()
    for line in lines:
        if "||" not in line or not line.lstrip().startswith("{"):
            parsed.append((line, None, None))
            continue
        head_text, body_text = line.split("||", 1)
        try:
            head = json.loads(head_text)
            raw_body = body_text.rstrip("|")
            body = json.loads(raw_body) if raw_body.strip() else {}
        except json.JSONDecodeError:
            parsed.append((line, None, None))
            continue
        if not isinstance(head, dict) or not isinstance(body, dict):
            parsed.append((line, None, None))
            continue
        parsed.append((line, head, body))
        if head.get("type") == "COMPONENT" and head.get("id"):
            components.add(str(head["id"]))

    designators: dict[str, str] = {}
    for _line, head, body in parsed:
        if not head or not body or head.get("type") != "ATTR":
            continue
        parent = str(body.get("parentId") or "")
        if (
            parent in components
            and body.get("key") == "Designator"
            and body.get("value")
        ):
            designators[parent] = str(body["value"])

    changed = False
    output: list[str] = []
    for line, head, body in parsed:
        if head is None or body is None or head.get("type") != "ATTR":
            output.append(line)
            continue
        key = body.get("key")
        parent = str(body.get("parentId") or "")
        touched = False
        if key == "Name" and parent in components:
            body["keyVisible"] = False
            if parent in designators:
                value = values.get(designators[parent], "")
                body["value"] = value
                body["valueVisible"] = bool(value)
            else:
                # 电源符号 / 端口：隐藏网络名（保留 Global Net Name 等电气属性）
                body["value"] = ""
                body["valueVisible"] = False
            touched = True
        elif key == "Value" and parent in designators:
            body["keyVisible"] = False
            body["valueVisible"] = False
            touched = True
        elif key == "NET":
            # 渲染器仍会画出 NET 文本；保留网名（电气连接依赖它），用白色隐藏显示。
            body["valueVisible"] = False
            body["keyVisible"] = False
            body["color"] = "#FFFFFF"
            touched = True
        if touched:
            changed = True
            output.append(_format_esch_record(head, body))
        else:
            output.append(line)
    if not changed:
        return False
    path.write_text("\n".join(output) + "\n", encoding="utf-8")
    return True


def apply_display_rules(project_dir: Path, design: dict[str, Any]) -> dict[str, int]:
    """节点 5 构建后统一图面文字：器件显示值（无值不显示）、隐藏网络名。"""
    values = _display_values(design)
    files = 0
    patched = 0
    for path in sorted(Path(project_dir).rglob("*.esch2")):
        if not path.is_file():
            continue
        files += 1
        try:
            if _patch_esch_display(path, values):
                patched += 1
        except OSError as exc:
            LOGGER.warning("节点5 图面文字修补失败（%s）：%s", path, exc)
    return {"files": files, "patched": patched}


# ---------------------------------------------------------------------------
# build.js
# ---------------------------------------------------------------------------
def run_build(
    design_path: Path,
    project_dir: Path,
    report_path: Path,
    base: Path,
    *,
    timeout: int = BUILD_TIMEOUT_SECONDS,
) -> BuildRun:
    """跑 `build.js --schematic-only`；报告由 build.js 自己写。"""
    root = Path(base)
    script = root / "scripts" / "build.js"
    if not script.is_file():
        raise BuildError(f"找不到 build.js：{script}")

    project_dir.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        "node",
        "scripts/build.js",
        "--design",
        str(Path(design_path).resolve()),
        "--dir",
        str(Path(project_dir).resolve()),
        "--schematic-only",
        "--report",
        str(Path(report_path).resolve()),
        # 同一次尝试重跑时覆盖 skill 自有文件；design.json 等用户文件不受影响。
        "--force",
    ]

    # 写临时文件而不是 PIPE，避免 Windows 下 GUI / CLI 子进程继承管道句柄。
    with tempfile.TemporaryDirectory(prefix="chipflow-node5-build-") as tmp:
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
        except subprocess.TimeoutExpired as exc:
            raise BuildError(f"build.js 超时（>{timeout}s）：{exc}") from exc
        except OSError as exc:
            raise BuildError(f"build.js 执行失败：{exc}") from exc

    return BuildRun(
        returncode=result.returncode,
        stdout=_tail(stdout),
        stderr=_tail(stderr),
        report_path=Path(report_path),
    )


# ---------------------------------------------------------------------------
# 报告解析与门禁判定
# ---------------------------------------------------------------------------
def _finding(
    gate: str,
    level: str,
    message: str,
    *,
    code: str = "",
    fix: str = "",
    ref: str = "",
    net: str = "",
) -> dict[str, Any]:
    return {
        "gate": gate,
        "code": code,
        "level": level,
        "message": str(message or "").strip(),
        "fix": str(fix or "").strip(),
        "ref": str(ref or ""),
        "net": str(net or ""),
    }


def _gate_items(report: dict[str, Any], gate: str) -> tuple[list, list]:
    payload = report.get(gate) or {}
    return list(payload.get("errors") or []), list(payload.get("warnings") or [])


def collect_findings(report: dict[str, Any]) -> list[dict[str, Any]]:
    """把四组门禁 / 客户端 DRC / audit 的条目统一成 finding 列表。"""
    findings: list[dict[str, Any]] = []

    for message in (report.get("validate") or {}).get("errors") or []:
        findings.append(_finding("validate", "error", message))
    for message in (report.get("validate") or {}).get("warnings") or []:
        findings.append(_finding("validate", "warn", message))

    for gate in ("erc", "intent"):
        for level, key in (("error", "errors"), ("warn", "warnings")):
            for item in (report.get(gate) or {}).get(key) or []:
                if isinstance(item, dict):
                    findings.append(
                        _finding(
                            gate,
                            level,
                            item.get("msg") or item.get("message") or "",
                            code=str(item.get("id") or item.get("code") or ""),
                            fix=str(item.get("fix") or ""),
                            ref=str(item.get("ref") or ""),
                            net=str(item.get("net") or ""),
                        )
                    )
                else:
                    findings.append(_finding(gate, level, item))

    for item in (report.get("lint") or {}).get("findings") or []:
        if isinstance(item, dict):
            findings.append(
                _finding(
                    "lint",
                    str(item.get("level") or "warn"),
                    item.get("msg") or item.get("message") or "",
                    code=str(item.get("code") or ""),
                    fix=str(item.get("fix") or ""),
                    ref=str(item.get("ref") or ""),
                    net=str(item.get("net") or ""),
                )
            )

    sch_drc = report.get("schDrc") or {}
    for item in sch_drc.get("violations") or []:
        if isinstance(item, dict):
            findings.append(
                _finding(
                    "schDrc",
                    "error",
                    item.get("message") or item.get("type") or "",
                    code=str(item.get("rule") or item.get("type") or ""),
                    net=str(item.get("net") or ""),
                )
            )

    audit = report.get("audit") or {}
    if audit and audit.get("ok") is False:
        for key, label in (
            ("missingPins", "引脚缺失"),
            ("ncViolations", "NC 约束冲突"),
            ("suspicions", "网表疑点"),
        ):
            for item in audit.get(key) or []:
                findings.append(
                    _finding("audit", "error", f"{label}：{item}")
                )
        diff = audit.get("diff") or {}
        for item in diff.get("nets") or []:
            findings.append(_finding("audit", "error", f"网表差异：{item}"))
    return findings


def build_suggestions(
    report: dict[str, Any],
    findings: list[dict[str, Any]],
    *,
    score: int,
    threshold: int,
) -> list[str]:
    """给节点 4 的局部修补建议：只搬运门禁的 fix，不自行改设计。"""
    suggestions: list[str] = []
    seen: set[str] = set()
    for item in findings:
        fix = item.get("fix") or item.get("message")
        if not fix:
            continue
        prefix = f"[{item.get('gate')} {item.get('code')}]".replace(" ]", "]")
        text = f"{prefix} {fix}".strip()
        if text in seen:
            continue
        seen.add(text)
        suggestions.append(text)

    if score < threshold and not any(
        item.get("gate") == "lint" for item in findings
    ):
        suggestions.append(
            f"lint 分数 {score} < 阈值 {threshold}：按 lint 规则压缩版面"
            "（移动重叠器件、导线正交、避免穿符号、端点落引脚）。"
        )
    audit = report.get("audit") or {}
    if audit and audit.get("ok") is False:
        suggestions.append(
            "audit 显示生成工程与声明电路不一致：按 build 报告的 "
            "missingPins / ncViolations 修正几何后局部修补（不重画整图）。"
        )
    return suggestions[:MAX_SUGGESTIONS]


def evaluate(
    report: dict[str, Any],
    *,
    attempt: int,
    returncode: int = 0,
) -> dict[str, Any]:
    """判定一次构建；返回 gate 摘要、findings、建议与结论。

    第 1 次要求 lint 100 分；第 2 次（唯一一次重试）不再要求 lint 分数，
    只要 error 总数为 0 且 audit 通过即判 ok。
    """
    threshold = threshold_for(attempt)
    validate_errors, validate_warnings = _gate_items(report, "validate")
    erc_errors, erc_warnings = _gate_items(report, "erc")
    intent_errors, intent_warnings = _gate_items(report, "intent")
    intent_ran = "intent" in report

    lint = report.get("lint") or {}
    lint_errors = int(lint.get("errors") or 0)
    lint_warnings = int(lint.get("warnings") or 0)
    score = int(lint.get("score") or 0)

    sch_drc = report.get("schDrc") or {}
    sch_counts = sch_drc.get("counts") or {}
    sch_errors = int(sch_counts.get("fatalError") or 0) + int(
        sch_counts.get("error") or 0
    )
    sch_warnings = int(sch_counts.get("warn") or 0)

    audit = report.get("audit") or {}
    audit_ok = audit.get("ok") is not False

    errors_total = (
        len(validate_errors)
        + len(erc_errors)
        + len(intent_errors)
        + lint_errors
        + sch_errors
    )
    gates = {
        "validate": {
            "errors": len(validate_errors),
            "warnings": len(validate_warnings),
            "ok": not validate_errors,
        },
        "erc": {
            "errors": len(erc_errors),
            "warnings": len(erc_warnings),
            "ok": not erc_errors,
        },
        "intent": {
            "errors": len(intent_errors),
            "warnings": len(intent_warnings),
            "ran": intent_ran,
            "ok": not intent_errors,
        },
        "lint": {
            "errors": lint_errors,
            "warnings": lint_warnings,
            "score": score,
            "min_score": threshold,
            "ok": lint_errors == 0 and score >= threshold,
        },
        "schDrc": (
            {
                "errors": sch_errors,
                "warnings": sch_warnings,
                "ok": sch_errors == 0,
            }
            if sch_drc
            else None
        ),
        "audit": {"ok": audit_ok},
    }

    findings = collect_findings(report)
    suggestions = build_suggestions(
        report, findings, score=score, threshold=threshold
    )
    gate_ok = errors_total == 0 and audit_ok
    ok = gate_ok and score >= threshold and returncode == 0

    if ok:
        status = "ok"
        error = ""
    elif attempt >= MAX_ATTEMPTS:
        status = "needs_human"
        error = (
            f"同一设计已构建 {attempt} 次（仅允许重试 1 次）仍未通过"
            f"（score={score}，threshold={threshold}，errors={errors_total}）；举手交人。"
        )
    else:
        status = "redraw"
        error = (
            f"构建门禁未通过（score={score}，threshold={threshold}，"
            f"errors={errors_total}）；带截图与 findings 回节点 4 做一次视觉自检并局部修补（不重画）。"
        )

    return {
        "threshold": threshold,
        "score": score,
        "gates": gates,
        "errors_total": errors_total,
        "findings": findings,
        "redraw_suggestions": suggestions,
        "status": status,
        "error": error,
    }


# ---------------------------------------------------------------------------
# 节点主体
# ---------------------------------------------------------------------------
def _resolve_design(state: Node5State) -> tuple[str, Path, Path]:
    lcsc = node1_datasheet.normalize_lcsc(str(state.get("lcsc") or ""))
    if lcsc is None:
        raise InputError("缺少 LCSC 编号：请用 --lcsc Cxxxxxxx 指定。")

    raw_design = str(state.get("design_path") or "").strip()
    if raw_design:
        design_path = Path(raw_design).expanduser().resolve()
    else:
        design_root = Path(
            str(state.get("design_root") or DEFAULT_DESIGN_ROOT)
        ).expanduser()
        design_path = (design_root / lcsc / "design.json").resolve()

    out_dir = (
        Path(str(state.get("out_dir") or DEFAULT_OUTPUT_ROOT)).expanduser().resolve()
        / lcsc
    )
    return lcsc, design_path, out_dir


def build(
    state: Node5State,
    *,
    runner: BuildRunner | None = None,
    screenshoter: Screenshoter | None = None,
    base: Path | None = None,
    attempt_override: int | None = None,
) -> dict[str, Any]:
    """执行一次节点 5，返回 state 增量（不抛已知业务错误）。

    build.js 落盘（并应用图面文字规则）后立即截图：截图与 findings 一并写入
    `build_attempt_<n>.json`，由节点 4 做唯一一次视觉自检与局部修补（不重画）。
    截图失败只记录在报告里，不把构建本身判失败；节点 6 仍会为交付另拍人审截图。
    """
    started_at = _now_iso()
    started = time.monotonic()

    try:
        lcsc, design_path, out_dir = _resolve_design(state)
        if not design_path.is_file():
            raise InputError(
                f"找不到节点 4 的 design.json：{design_path}"
                "（节点 4 尚未完成几何绘制，或 --design 指错了路径）。"
            )
        design = _read_json(design_path)
        if not isinstance(design.get("sch"), dict):
            raise InputError(
                f"design.json 没有 sch 几何：{design_path}"
                "（节点 5 只接受节点 4 绘制后的设计）。"
            )
    except InputError as exc:
        LOGGER.error("节点5 输入失败：%s", exc)
        return {"status": "failed", "error": str(exc)}

    out_dir.mkdir(parents=True, exist_ok=True)
    attempt = attempt_override if attempt_override is not None else next_attempt(out_dir)
    if attempt > MAX_ATTEMPTS:
        report = {
            "lcsc": lcsc,
            "attempt": attempt,
            "max_attempts": MAX_ATTEMPTS,
            "status": "needs_human",
            "score": 0,
            "error": (
                f"同一设计已有 {attempt - 1} 次构建记录，超过重试上限 "
                f"{MAX_ATTEMPTS} 次（首次 + 重试 1 次）；举手交人。"
            ),
            "started_at": started_at,
            "finished_at": _now_iso(),
            "duration_seconds": round(time.monotonic() - started, 2),
        }
        _write_json(out_dir / "build_exhausted.json", report)
        return {
            "build_report": report,
            "status": "needs_human",
            "error": report["error"],
        }

    attempt_dir = out_dir / f"attempt_{attempt}"
    attempt_dir.mkdir(parents=True, exist_ok=True)
    design_snapshot = attempt_dir / "design.json"
    shutil.copy2(design_path, design_snapshot)
    report_path = out_dir / f"build_attempt_{attempt}.json"
    raw_report_path = out_dir / f"build_raw_attempt_{attempt}.json"

    active_runner = runner or (
        lambda d, p, r, b: run_build(d, p, r, b)
    )
    root = Path(base) if base is not None else skill_dir()
    try:
        run = active_runner(design_snapshot, attempt_dir, raw_report_path, root)
    except BuildError as exc:
        LOGGER.error("节点5 构建执行失败：%s", exc)
        return {"status": "failed", "error": str(exc)}

    try:
        raw_report = _read_json(run.report_path)
    except InputError as exc:
        # 没有报告通常意味着 design 预校验失败（exit 2）或 build.js 早期 die。
        detail = run.stderr or run.stdout or str(exc)
        error = (
            f"build.js 未产出报告（退出码 {run.returncode}）：{detail}"
        )
        if run.returncode == 2:
            # 设计结构错误：仍算一次构建尝试，必须带建议回节点 4，避免原地循环。
            status = "needs_human" if attempt >= MAX_ATTEMPTS else "redraw"
            report = {
                "lcsc": lcsc,
                "attempt": attempt,
                "max_attempts": MAX_ATTEMPTS,
                "status": status,
                "threshold": threshold_for(attempt),
                "score": 0,
                "errors_total": 1,
                "gates": {},
                "findings": [
                    _finding("validate", "error", detail or "设计结构校验失败")
                ],
                "redraw_suggestions": [f"[validate] {detail}".strip()],
                "screenshots": [],
                "screenshot": {
                    "returncode": None,
                    "attempts": 0,
                    "stdout_tail": "",
                    "stderr_tail": "",
                    "files": [],
                    "error": "build.js 未产出报告/工程，没有可返回节点 4 的截图。",
                },
                "design_path": str(design_snapshot.resolve()),
                "design_source_path": str(design_path),
                "project_dir": str(attempt_dir.resolve()),
                "eprj3": "",
                "build_report_path": "",
                "aggregated_report_path": str(report_path.resolve()),
                "build": {
                    "returncode": run.returncode,
                    "command": [],
                    "stdout_tail": run.stdout,
                    "stderr_tail": run.stderr,
                },
                "raw_build_report": {},
                "started_at": started_at,
                "finished_at": _now_iso(),
                "duration_seconds": round(time.monotonic() - started, 2),
                "error": error,
            }
            _write_json(report_path, report)
            LOGGER.error("节点5 %s：%s", status, error)
            return {
                "design": design,
                "attempt": attempt,
                "build_report": report,
                "status": status,
                "error": error,
            }
        status = "failed"
        LOGGER.error("节点5 %s：%s", status, error)
        return {"status": status, "error": error}

    display_patch = apply_display_rules(attempt_dir, design)
    if display_patch.get("patched"):
        LOGGER.info(
            "节点5 图面文字已应用：器件只显示值、隐藏网络名（%d 个 .esch2）",
            display_patch["patched"],
        )

    # 构建完成后立即截图：返回给节点 4 做唯一一次视觉自检（带 findings / 不合格项）。
    # 必须放在图面文字修补之后，截图才是最终交付形态。
    active_screenshoter = screenshoter or run_screenshot
    screenshot_info: dict[str, Any] = {
        "returncode": None,
        "attempts": 0,
        "stdout_tail": "",
        "stderr_tail": "",
        "files": [],
        "error": "",
    }
    screenshots: list[str] = []
    try:
        shot = active_screenshoter(attempt_dir, attempt_dir / "screenshots", root)
        screenshot_info = shot.as_dict()
        if shot.returncode != 0 or not shot.files:
            screenshot_info["error"] = (
                f"截图失败（退出码 {shot.returncode}，{shot.attempts} 次尝试）："
                f"{shot.stderr or shot.stdout or '没有产出 PNG'}"
            )
        else:
            screenshots = list(shot.files)
    except ScreenshotError as exc:
        screenshot_info["error"] = str(exc)
    except Exception as exc:  # noqa: BLE001 - 截图异常只记录，不阻断构建报告
        screenshot_info["error"] = f"截图异常：{exc}"
    if screenshot_info.get("error"):
        LOGGER.warning("节点5 截图不可用：%s", screenshot_info["error"])
    else:
        LOGGER.info("节点5 截图完成：%d 张", len(screenshots))

    evaluation = evaluate(raw_report, attempt=attempt, returncode=run.returncode)
    eprj3_files = sorted(
        str(path.resolve()) for path in attempt_dir.glob("*.eprj3")
    )

    report: dict[str, Any] = {
        "lcsc": lcsc,
        "attempt": attempt,
        "max_attempts": MAX_ATTEMPTS,
        "status": evaluation["status"],
        "threshold": evaluation["threshold"],
        "score": evaluation["score"],
        "errors_total": evaluation["errors_total"],
        "gates": evaluation["gates"],
        "findings": evaluation["findings"],
        "redraw_suggestions": evaluation["redraw_suggestions"],
        "design_path": str(design_snapshot.resolve()),
        "design_source_path": str(design_path),
        "project_dir": str(attempt_dir.resolve()),
        "eprj3": eprj3_files[0] if eprj3_files else "",
        "screenshots": screenshots,
        "screenshot": screenshot_info,
        "build_report_path": str(Path(run.report_path).resolve()),
        "aggregated_report_path": str(report_path.resolve()),
        "build": {
            "returncode": run.returncode,
            "command": [
                "node",
                "scripts/build.js",
                "--design",
                str(design_snapshot.resolve()),
                "--dir",
                str(attempt_dir.resolve()),
                "--schematic-only",
                "--report",
                str(Path(run.report_path).resolve()),
                "--force",
            ],
            "stdout_tail": run.stdout,
            "stderr_tail": run.stderr,
        },
        "raw_build_report": raw_report,
        "started_at": started_at,
        "finished_at": _now_iso(),
        "duration_seconds": round(time.monotonic() - started, 2),
        "error": evaluation["error"],
    }
    _write_json(report_path, report)
    LOGGER.info(
        "节点5 完成：attempt=%d status=%s score=%d threshold=%d",
        attempt,
        report["status"],
        report["score"],
        report["threshold"],
    )
    return {
        "design": design,
        "attempt": attempt,
        "build_report": report,
        "status": report["status"],
        "error": report["error"],
    }


def build_graph(
    *,
    runner: BuildRunner | None = None,
    screenshoter: Screenshoter | None = None,
    base: Path | None = None,
    attempt_override: int | None = None,
):
    """构建节点 5 的 LangGraph 子图（START → build → END）。"""

    def node(state: Node5State) -> dict[str, Any]:
        return build(
            state,
            runner=runner,
            screenshoter=screenshoter,
            base=base,
            attempt_override=attempt_override,
        )

    builder = StateGraph(Node5State)
    builder.add_node("build", node)
    builder.add_edge(START, "build")
    builder.add_edge("build", END)
    return builder.compile()


# 模块级图：`langgraph.json` 通过这个变量发现它。
graph = build_graph()


# ---------------------------------------------------------------------------
# 命令行
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(
        prog="chipflow-node5",
        description="节点 5：build.js 构建门禁 → .eprj3 + build_attempt_<n>.json",
    )
    parser.add_argument("-c", "--lcsc", required=True, help="LCSC 编号")
    parser.add_argument(
        "--design",
        default="",
        help="节点 4 的 design.json（默认 work/node4/<LCSC>/design.json）",
    )
    parser.add_argument(
        "--out-dir", default="", help="节点 5 输出根目录（默认 work/node5）"
    )
    args = parser.parse_args(argv)

    lcsc = node1_datasheet.normalize_lcsc(args.lcsc)
    if lcsc is None:
        print(f"[节点5] LCSC 编号不合法：{args.lcsc}", file=sys.stderr)
        return 1

    state: Node5State = {
        "lcsc": lcsc,
        "design_path": args.design,
        "out_dir": args.out_dir or str(DEFAULT_OUTPUT_ROOT),
    }
    result = build(state)
    report = result.get("build_report") or {}
    status = result.get("status")

    if status == "ok":
        print("[节点5] 构建通过：", file=sys.stdout)
        print(f"  .eprj3            {report.get('eprj3', '')}")
        for image in report.get("screenshots") or []:
            print(f"  构建截图          {image}")
        print(f"  build 报告        {report.get('aggregated_report_path', '')}")
        print(f"  原始 build 报告   {report.get('build_report_path', '')}")
        print(
            f"  分数              {report.get('score', 0)}/100"
            f"（阈值 {report.get('threshold', 0)}，第 {report.get('attempt', 0)} 次）"
        )
        print(f"  工程目录          {report.get('project_dir', '')}")
        if report.get("attempt") == 1 and not (report.get("screenshot") or {}).get("error"):
            print(
                f"  视觉自检          uv run chipflow-node4 --lcsc {report.get('lcsc', '')} --review"
                "（节点4唯一一次看图与局部修补；无问题可直接进入节点6）"
            )
        return 0

    if status == "redraw":
        print("[节点5] 未通过：带截图与不合格项回节点 4 做视觉自检并局部修补（不重画）：", file=sys.stdout)
        print(
            f"  第 {report.get('attempt', 0)} 次 / 阈值 "
            f"{report.get('threshold', 0)} 分；当前 {report.get('score', 0)} 分"
        )
        for suggestion in report.get("redraw_suggestions") or []:
            print(f"  - {suggestion}")
        for image in report.get("screenshots") or []:
            print(f"  构建截图          {image}")
        if (report.get("screenshot") or {}).get("error"):
            print(f"  截图失败          {report['screenshot']['error']}")
        print(f"  build 报告        {report.get('aggregated_report_path', '')}")
        print("  下一步            uv run chipflow-node4 --lcsc {lcsc} --review".format(
            lcsc=report.get("lcsc", "")
        ))
        return 3

    if status == "needs_human":
        print("[节点5] 举手交人：连续构建仍未达标。", file=sys.stdout)
        print(f"  原因：{result.get('error', '')}")
        if report.get("aggregated_report_path"):
            print(f"  build 报告        {report.get('aggregated_report_path')}")
        return 2

    print(f"[节点5] 失败：{result.get('error', '未知错误')}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
