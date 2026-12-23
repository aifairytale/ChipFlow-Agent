async def main(args: Args) -> Output:
    import hashlib
    import json
    import re

    p = args.params
    task = p["task_id"]
    if not re.fullmatch(r"[0-9a-f]{32}", task):
        raise ValueError("任务标识不合法")
    obj = json.loads(p["artifact"])
    stock = json.loads(p["inventory"])
    digest = hashlib.sha256(p["input"].strip().encode()).hexdigest()
    if obj.get("id") != task or stock["input_hash"] != digest or obj.get("input_hash") != digest:
        raise ValueError("产物与需求或任务不匹配")
    errors = list(obj.get("issues", []))
    files = obj.get("artifacts", [])
    failed = p["state"] == "failed"
    eda = obj.get("eda", {})
    shortages = []
    unknown = []
    no_stock = []
    summary = obj.get("summary", "")
    if any(
        not isinstance(f, str)
        or not f.startswith(".runtime/runs/" + task + "/")
        or ".." in f.split("/")
        or "\\" in f
        for f in files
    ):
        raise ValueError("产物路径不属于本次任务")
    if not failed:
        if not files or not obj.get("summary"):
            errors.append("缺少设计任务产物")
            failed = True
        if stock["badge"] and not obj.get("eda", {}).get("plan_passed"):
            errors.append("尚未通过 EPRJ3 构建预检")
        for role, r in stock["roles"].items():
            required = eda.get("required_per_board", {}).get(role, r["qty"])
            if not any(
                v["code"] == r["selected"] and v["available"] == "in" and v["stock"] >= required
                for v in r["candidates"]
            ):
                shortages.append(role)
                if all(v["stock"] is not None and v["stock"] < required for v in r["candidates"]):
                    no_stock.append(role)
                    errors.append(f"{role} 需 {required} 件，贴片可用数量不足")
                else:
                    unknown.append(role)
                    errors.append(f"{role} 需 {required} 件，本轮贴片库存未核实")
        errors.append("库存未占料，候选等待人工评审，禁止直接投产")
        if eda.get("generated"):
            result = f"候选共 {eda['parts']} 个器件、{eda['sheets']} 页原理图、{eda['layers']} 层 PCB。"
            if eda["pcb_client_drc"] == "passed":
                result += "客户端 PCB DRC 通过，尚需人工审查。"
            elif eda["pcb_client_drc"] == "failed":
                result += "客户端 PCB DRC 未通过。"
                groups = eda.get("pcb_drc_groups", {}).get("Connection Error")
                if groups:
                    result += f"存在 {groups} 组未连接网络。"
            else:
                result += "客户端 PCB DRC 未完成。"
            if no_stock:
                result += "库存不足项为 " + "、".join(no_stock) + "。"
            if unknown:
                result += f"另有 {len(unknown)} 类库存本轮未核实。"
            summary = result + summary
    info = dict(
        checked_at=stock["checked_at"],
        scope=stock["scope"],
        eda=eda,
        shortages=shortages,
        insufficient=no_stock,
        unknown=unknown,
        previous={
            c["code"]: c["previous"]
            for r in stock["roles"].values()
            for c in r["candidates"]
            if "previous" in c
        },
        cached={
            c["code"]: c["checked_at"]
            for r in stock["roles"].values()
            for c in r["candidates"]
            if c.get("cached")
        },
        selected={k: v["selected"] if k not in shortages else "" for k, v in stock["roles"].items()},
        counts={c["code"]: c.get("stock") for r in stock["roles"].values() for c in r["candidates"]},
    )

    def pack(v):
        return json.dumps(v, ensure_ascii=False, separators=(",", ":"))

    return dict(
        status="failed" if failed else "needs_human",
        task_id=task,
        agent=obj["agent"],
        summary=summary,
        evidence=pack(info),
        issues=pack(errors),
        artifacts=pack(files),
    )
