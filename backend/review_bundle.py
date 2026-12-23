"""Write a local review-only ZIP from validated evidence. Never include credentials or console logs."""

import json
import subprocess
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from agent import ROOT, RUNTIME, SKILL
from eda.build import digest


def check_copy(archive, files):
    """Reopen only a freshly verified export, extracted independently of the source."""
    with TemporaryDirectory(prefix="review-", dir=RUNTIME) as directory:
        for name in files:
            path = Path(directory, name)
            if not path.resolve().is_relative_to(Path(directory).resolve()):
                raise ValueError("Invalid review path")
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(archive.read(name))
        subprocess.run(
            [
                "node",
                SKILL / "scripts/netcheck.js",
                "--dir",
                "easyeda",
                "--design",
                "design.json",
                "--quiet",
            ],
            cwd=directory,
            check=True,
            timeout=60,
        )
        subprocess.run(
            ["node", ROOT / "backend/eda/reopen.cjs"],
            cwd=directory,
            check=True,
            timeout=240,
        )


def bundle(folder, manifest, stock, report, stock_execution=None, reopen=False):
    out = RUNTIME / "reviews"
    out.mkdir(exist_ok=True)
    name = folder.name
    path = out / ("review-" + name + ".zip")
    temp = path.with_suffix(".partial")
    eda = manifest["eda"]
    files = {}
    project_suffixes = {".eprj3", ".esch2", ".epcb2", ".ecfg", ".evar"}
    for rel, expected in manifest["sha256"].items():
        portable = PurePosixPath(rel)
        if (
            portable.is_absolute()
            or ".." in portable.parts
            or "\\" in rel
            or ":" in rel
            or not (
                rel
                in {
                    "design.json",
                    "bom.csv",
                    "stock.json",
                    "review.json",
                    "pcb-check.json",
                    "netcheck.json",
                }
                or (rel.startswith("easyeda/") and portable.suffix in project_suffixes)
            )
        ):
            continue
        data = (folder / rel).read_bytes()
        if digest(data) != expected:
            raise ValueError("Source changed while packaging")
        files[rel] = data
    complete = {
        f.relative_to(folder).as_posix()
        for f in (folder / "easyeda").rglob("*")
        if f.is_file() and ".tmp" not in f.parts
    }
    if complete != {k for k in files if k.startswith("easyeda/")}:
        raise ValueError("A project dependency is missing or unrecognized")
    entry = next(k for k in files if k.endswith(".eprj3"))
    # The upstream build report contains absolute paths. Make the review copy portable.
    text = (folder / "build-report.json").read_text(encoding="utf8")
    local = json.dumps(str(folder), ensure_ascii=False)[1:-1]
    clean = text.replace(local, ".")
    json.loads(clean)
    files["build-report.json"] = clean.encode()
    s = report["schDrc"]["counts"]
    issues = "\n".join("- " + issue for issue in manifest["issues"])
    stock_note = "表中数量来自本次构建的 stock.json。"
    fresh = None
    if stock_execution:
        if not stock_execution.isdigit():
            raise ValueError("Invalid stock execution")
        update = (out / f"stock-{name}-{stock_execution}.json").read_bytes()
        fresh = json.loads(update)
        if (
            fresh["design_sha256"] != eda["design_sha256"]
            or fresh["task"] != name
            or fresh["execution"] != stock_execution
            or fresh["inventory"]["input_hash"] != manifest["input_hash"]
        ):
            raise ValueError("Stock check belongs to a different candidate")
        files["stock-recheck.json"] = update
        stock_note = (
            "表中数量来自单独复查的 stock-recheck.json。原始 BOM 和 stock.json 保留构建当时的记录。"
        )
    stock_lines = []
    for role, detail in stock["roles"].items():
        qty = eda["required_per_board"].get(role)
        if not qty:
            continue
        selected = detail["selected"] or detail["candidates"][0]["code"]
        row = next(x for x in detail["candidates"] if x["code"] == selected)
        url = row["url"]
        old = row.get("previous")
        if fresh:
            value = fresh["rows"][role]
            if value["qty"] != qty or value["code"] != selected:
                raise ValueError("Recheck does not match the original BOM")
            live = next(
                (c for c in fresh["inventory"]["roles"][role]["candidates"] if c["code"] == selected), {}
            )
            if live.get("stock") != value["stock"]:
                raise ValueError("Stock observation mismatch")
            old = live.get("previous", old)
            row = value
        count = row["stock"] if row["stock"] is not None else "未核实"
        if row["stock"] is None and old:
            count += f"（上次记录 {old['stock']}，{old['checked_at']}）"
        stock_lines.append(f"| {role} | [{selected}]({url}) | {qty} | {count} | {row['checked_at']} |")
    counts = eda.get("pcb_drc_groups", {})
    summary = f"""# ChipFlow 工程评审包

**仅供评审，禁止投产。** 本次任务为 {name}。请完整解压后，用嘉立创 EDA 专业版打开 `{entry}`。

| 核对项 | 本次记录 |
|---|---|
| 工程 | {eda["sheets"]} 页原理图，{eda["parts"]} 个器件，{eda["layers"]} 层板 |
| 网络 | {eda["net_counts"]["nets"]} 个逻辑网络，{eda["net_counts"]["pins"]} 个已分配网络的引脚，同步后核对一致 |
| 客户端原理图 DRC | 致命 {s.get("fatalError", 0)}，错误 {s.get("error", 0)}，警告 {s.get("warn", 0)} |
| 脚本原理图布局检查 | 错误 {eda["lint_errors"]}，警告 {eda["lint_warnings"]}，详见 build-report.json |
| 客户端 PCB DRC | {eda["pcb_client_drc"]}，连接错误组数 {counts.get("Connection Error", 0)}，详见 pcb-check.json |
| 铜线 | {eda["routed_segments"]} 段。内层名称只表达层叠意图。 |

## 单板用量和物料证据

{stock_note}库存是嘉立创国内贴片库的公开快照，未占料。时间为 UTC。数量未知的料不能按有货处理。没有可用料号时，表中保留用于设计的占位候选，其他候选可在 stock.json 中复查。

| 分组 | 立创编号 | 用量 | 查询数量 | 核对时间 |
|---|---|---|---|---|
{chr(10).join(stock_lines)}

## 评审事项

以下内容含构建前的 Agent 建议和构建后的检查结果。实际 DRC 以工程报告为准。

{issues}

## 文件说明

design.json 是候选设计源，bom.csv 可查看每颗物料的位号。review.json 为构建前的模型评审，netcheck.json 为最后一次同步后的网络对照。SHA256.json 记录包内文件的摘要。本包不含生产文件或用户登录数据。
"""
    files["README.md"] = summary.encode()
    files["SHA256.json"] = json.dumps(
        {k: digest(v) for k, v in files.items()}, indent=2, ensure_ascii=False
    ).encode()
    with ZipFile(temp, "w", compression=ZIP_DEFLATED, compresslevel=5) as archive:
        for rel, data in files.items():
            archive.writestr(rel, data)
    with ZipFile(temp) as archive:
        if (
            sorted(archive.namelist()) != sorted(files)
            or archive.testzip()
            or any(archive.read(k) != v for k, v in files.items())
        ):
            raise ValueError("Invalid ZIP contents")
        if reopen:
            check_copy(archive, files)
    temp.replace(path)
    return path
