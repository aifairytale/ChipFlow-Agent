async def main(args: Args) -> Output:
    """核对嘉立创国内贴片元器件库。商城库存不视为可贴片数量。"""
    import asyncio
    import datetime
    import hashlib
    import json
    import os
    import re
    import tempfile

    import httpx

    p = args.params
    raw = p["input"].strip()
    from eda.rules import matches

    # 仅对命中该参考板的输入启用已知器件候选。型号来自原始需求，严禁改写用户指定器件。
    badge = matches(raw)
    catalog = (
        {
            "MCU": (1, "C3001172"),
            "DRIVER": (2, "C5444737 C5444738 C5205198"),
            "LED": (256, "C130719"),
            "IMU": (1, "C967633"),
            "LDO": (1, "C82942"),
            "XTAL": (1, "C481407"),
            "USB": (1, "C165948"),
            "PTC": (1, "C315894"),
            "KEY": (3, "C318884"),
            "SWD": (1, "C5116483"),
            "R_PULL": (4, "C25900"),
            "R_CC": (2, "C25905"),
            "R_BOOT": (2, "C25744"),
            "C_100N": (10, "C1525"),
            "C_1U": (3, "C52923"),
            "C_10U": (3, "C15850"),
            "C_XTAL": (2, "C1548"),
        }
        if badge
        else {}
    )
    for code in re.findall(r"(?<![A-Z0-9])C[0-9]{3,11}(?![A-Z0-9])", raw.upper())[:8]:
        if not any(code in x.split() for _, x in catalog.values()):
            catalog[code] = (1, code)
    base = "https://www.jlc-smt.com"
    endpoint = base + "/api/smtComponentOrder/componentSearchController/selectComponentStockDetail"
    end = asyncio.get_running_loop().time() + 82

    def now():
        return datetime.datetime.now(datetime.timezone.utc).isoformat()

    async def fetch(client, code):
        url = base + "/lcsc/detail/" + code + ".html"
        out = dict(code=code, url=url, available="unknown", stock=None, checked_at=now())
        if asyncio.get_running_loop().time() >= end:
            return dict(out, error="库存核验时间已用完")
        try:
            # 初始 HTML 中的 stockNum 可能为占位值。它只用于确认 SKU、型号和封装。
            r = await client.get(url)
            r.raise_for_status()
            m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', r.text, re.S)
            if not m:
                return dict(out, error="未返回产品信息")
            product = json.loads(m[1])["props"]["pageProps"]["goodsDetailVO"]
            if product["componentCode"] != code or not product.get("componentModel"):
                return dict(out, error="产品页料号不匹配")
            out.update(
                model=product["componentModel"],
                spec=product.get("componentSpecification"),
                library=product.get("orderLibraryType"),
            )
            # 仅使用当前匿名会话的同源请求，不传递用户/Coze 凭据。
            headers = {"Referer": url, "Accept": "application/json, text/plain, */*", "Origin": base}
            xsrf = client.cookies.get("XSRF-TOKEN")
            if xsrf:
                headers["X-XSRF-TOKEN"] = xsrf
            r = await client.post(
                endpoint, headers=headers, json=dict(componentCode=code, selectPriceInquiryFlag=True)
            )
            r.raise_for_status()
            data = r.json()
            item = data["data"]["componentGoodsDetailVO"]
            # 公开查询通常只返回对应请求的数量，componentCode 可能为空。
            if data["code"] != 200 or item.get("componentCode") not in (None, code):
                return dict(out, error="库存响应与产品不匹配")
            count = item["stockNum"]
            if type(count) is not int or count < 0:
                return dict(out, error="未知库存数量")
            out.update(stock=count, available="in" if count else "out", checked_at=now())
        except (
            KeyError,
            ValueError,
            TypeError,
            AttributeError,
            httpx.HTTPError,
            httpx.CookieConflict,
        ) as exc:
            out["error"] = type(exc).__name__
        return out

    # 仅缓存由国内公开接口返回且通过料号校验的这一条记录，不落盘会话 Cookie。
    cache_root = os.environ.get("CHIPFLOW_TASK_DIR")

    def cached_item(code):
        if not cache_root:
            return None
        try:
            path = os.path.join(cache_root, code + ".stock")
            with open(path, "r", encoding="utf8") as f:
                cached = json.loads(f.read(8192))
            checked = datetime.datetime.fromisoformat(cached["checked_at"])
            age = (datetime.datetime.now(datetime.timezone.utc) - checked).total_seconds()
            if (
                cached["code"] != code
                or cached["url"] != base + "/lcsc/detail/" + code + ".html"
                or type(cached["stock"]) is not int
                or cached["stock"] < 0
                or not cached["model"]
                or cached["available"] != ("in" if cached["stock"] else "out")
                or not 0 <= age < 86400
            ):
                return None
            return cached, age
        except (ValueError, OSError, KeyError, TypeError):
            return None

    def remember(item):
        if not cache_root or item["available"] == "unknown":
            return
        path = os.path.join(cache_root, item["code"] + ".stock")
        try:
            with tempfile.NamedTemporaryFile("w", dir=cache_root, encoding="utf8", delete=False) as f:
                json.dump(item, f, ensure_ascii=False)
            os.replace(f.name, path)
        except OSError:
            return

    roles = {}
    unavailable = 0
    async with httpx.AsyncClient(timeout=5, trust_env=False, follow_redirects=False) as client:
        for role, (qty, choices) in catalog.items():
            options = []
            selected = ""
            for code in choices.split():
                previous = cached_item(code)
                if previous and previous[1] < 600:
                    item = dict(previous[0], cached=True)
                elif unavailable >= 2:
                    item = dict(
                        code=code,
                        url=base + "/lcsc/detail/" + code + ".html",
                        checked_at=now(),
                        stock=None,
                        available="unknown",
                        error="站点连续未返回产品页，已暂停本轮请求",
                    )
                else:
                    if asyncio.get_running_loop().time() < end:
                        await asyncio.sleep(0.7)
                    item = await fetch(client, code)
                    unavailable = unavailable + 1 if item.get("error") == "未返回产品信息" else 0
                    remember(item)
                if item["available"] == "unknown" and previous:
                    item["previous"] = dict(
                        checked_at=previous[0]["checked_at"], stock=previous[0]["stock"]
                    )
                options.append(item)
                if item["available"] == "in" and item["stock"] >= qty:
                    selected = code
                    break
            roles[role] = dict(qty=qty, selected=selected, candidates=options)
    result = dict(
        scope="嘉立创国内贴片元器件库公开库存快照，未占料",
        source=endpoint,
        checked_at=now(),
        input_hash=hashlib.sha256(raw.encode()).hexdigest(),
        roles=roles,
        badge=badge,
    )
    return {"inventory": json.dumps(result, ensure_ascii=False, separators=(",", ":"))}
