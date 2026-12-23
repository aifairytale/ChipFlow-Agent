"""Lower a small agent-authored, verified-library circuit into upstream design.json."""

import re

from .badge import mil


def number(n, lo, hi):
    if type(n) not in (float, int) or not lo <= n <= hi:
        raise ValueError("尺寸或坐标越界")
    return n


def design(devices, spec):
    w = number(spec["width_mm"], 5, 300)
    h = number(spec["height_mm"], 5, 300)
    if (
        spec["layers"] not in (2, 4)
        or not isinstance(spec["parts"], list)
        or not 1 <= len(spec["parts"]) <= 24
    ):
        raise ValueError("不支持的层数或器件数")
    board = {"width": mil(w), "height": mil(h), "layers": spec["layers"]}
    sch = {"place": {}, "wires": [], "ports": []}
    pcb = {"place": {}, "tracks": [], "vias": []}
    result = dict(
        name="Circuit-REVIEW", board=board, parts=[], sheets=1, sheetNames=["Circuit"], sch=sch, pcb=pcb
    )
    roles = {}
    for i, part in enumerate(spec["parts"]):
        ref, code, pins = part["id"], part["lcsc"], part["pins"]
        if not re.fullmatch("[A-Z]{1,5}[1-9][0-9]{0,3}", ref) or ref in roles:
            raise ValueError("位号无效或重复")
        device = devices[code]
        hot = device["symbol"]["pins"]
        if set(pins) != {p["pinNumber"] for p in hot} or not isinstance(pins, dict):
            raise ValueError("引脚集合不匹配 " + ref)
        if not all(re.fullmatch(r"[A-Za-z_0-9]{1,32}", n) for n in pins.values()):
            raise ValueError("无效网络名 " + ref)
        x, y, a = part["at_mm"]
        if a not in (0, 90, 180, 270):
            raise ValueError("放置角度不是直角")
        pcb["place"][ref] = [mil(number(x, 0, w)), mil(number(y, 0, h)), a]
        sx, sy = 200 + 420 * (i % 4), 200 + 400 * (i // 4)
        sch["place"][ref] = [sx, sy, 0]
        result["parts"].append(dict(id=ref, ic=device["name"], lcsc=code, pins=pins))
        roles[ref] = code
        for pin in hot:
            net = pins[pin["pinNumber"]]
            if net == "NC":
                continue
            a, b = sx + pin["x"], sy + pin["y"]
            dx, dy = {"left": (-1, 0), "right": (1, 0), "top": (0, 1), "bottom": (0, -1)}[pin["side"]]
            sch["wires"].append(
                dict(sheet=1, net=net, points=[[a, b], [a + 20 * dx, b + 20 * dy]], label=True)
            )
    if not sch["wires"]:
        raise ValueError("候选未声明任何网络")
    return result, roles
