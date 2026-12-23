"""Prompt badge reference recipe. Emits review-only source, no production claims."""

from decimal import Decimal


def mil(value):
    return float(round(Decimal(str(value)) / Decimal("0.0254"), 5))


def design(devices, pin_choice="PB6/PB7"):
    """Use verified library pin hotspots, with dimensional layout intent in mm."""
    if pin_choice not in {"PB6/PB7", "PB8/PB9"}:
        raise ValueError("Unsupported I2C1 resource")
    sch = {"place": {}, "wires": [], "ports": [], "flags": []}
    pcb = {"place": {}, "tracks": [], "vias": []}
    result = {
        "name": "PromptBadge-REVIEW",
        "board": {"width": mil(96.5), "height": mil(49.5), "layers": 4},
        "parts": [],
        "sheets": 3,
        "sheetNames": ["Controller", "Left 16x8", "Right 16x8"],
        "blocks": [dict(title=t, sheet=i, parts=[]) for i, t in enumerate(["Core", "Left", "Right"], 1)],
        "sch": sch,
        "pcb": pcb,
    }
    components = {}
    cross = {"V5", "GND", "SCL1", "SDA1", "SCL2", "SDA2"}
    ports = set()
    taps = {}

    def put(role, ref, nets, sx, sy, x, y, sheet=1, angle=0):
        sx, sy = round(sx / 10) * 10, round(sy / 10) * 10
        device = devices[role]
        pins = device["symbol"]["pins"]
        if isinstance(nets, list):
            nets = dict(enumerate(nets, 1))
        nets = {str(k): v for k, v in nets.items()}
        numbers = {p["pinNumber"] for p in pins}
        if ref in components or not set(nets) <= numbers or not device["supplierId"]:
            raise ValueError(f"Unknown pin or repeated component {ref}")
        if numbers != set(nets) and role not in ("MCU", "USB"):
            raise ValueError("Missing pin assignment " + ref)
        names = {p["pinNumber"]: p["pinName"] for p in pins}
        checks = {
            "LED": {"1": "K", "2": "A"},
            "MCU": {
                "42": "PB6",
                "43": "PB7",
                "45": "PB8",
                "46": "PB9",
                "21": "PB10",
                "22": "PB11",
                "32": "PA11",
                "33": "PA12",
            },
            "IMU": {"12": "CS", "13": "SCL", "14": "SDA"},
            "LDO": {"1": "VIN", "5": "VOUT"},
            "DRIVER": {
                "1": "VSS",
                "26": "SCL",
                "27": "SDA",
                "28": "VDD",
                **{str(25 - i): f"ROW{i}" for i in range(16)},
                **{str(2 + i): f"COM{i}" for i in range(8)},
            },
        }
        for k, expected in checks.get(role, {}).items():
            if names.get(k, "").split("/")[0] != expected:
                raise ValueError(f"Pin mismatch {ref}.{k}")
        links = {p["pinNumber"]: nets.get(p["pinNumber"], "NC") for p in pins}
        result["parts"].append(dict(id=ref, ic=device["name"], lcsc=device["supplierId"], pins=links))
        result["blocks"][sheet - 1]["parts"].append(ref)
        components[ref] = role
        sch["place"][ref] = [sx, sy, 0]
        pcb["place"][ref] = [mil(x), mil(y), angle]
        for pin in pins:
            net = links[pin["pinNumber"]]
            if net == "NC":
                continue
            a, b = sx + pin["x"], sy + pin["y"]
            dx, dy = {"left": (-1, 0), "right": (1, 0), "top": (0, 1), "bottom": (0, -1)}[pin["side"]]
            end = [a + 20 * dx, b + 20 * dy]
            if role == "LED":
                # A vertical anode bus per column, a horizontal cathode bus per row.
                # Crossings are strictly interior. Only taps share an endpoint.
                if pin["y"] != 0 or (pin["pinNumber"], pin["x"]) not in (("1", -20), ("2", 20)):
                    raise ValueError("LED symbol geometry changed")
                chain = [[a, b], end]
                if pin["pinNumber"] == "1":
                    chain.append([end[0], end[1] - 40])
                taps.setdefault((sheet, net), []).append(chain[-1])
                sch["wires"].append(dict(sheet=sheet, net=net, points=chain, label=False))
                continue
            if ref == "F1" and net == "VBUS":
                sch["flags"].append(dict(sheet=1, net=net, at=end, kind="up"))
            port = net in cross and (net, sheet) not in ports
            sch["wires"].append(dict(sheet=sheet, net=net, points=[[a, b], end], label=not port))
            if port:
                sch["ports"].append(dict(sheet=sheet, net=net, at=end, kind="BI"))
                ports.add((net, sheet))

    mcu = {
        1: "V33",
        5: "OSC_I",
        6: "OSC_O",
        7: "NRST",
        8: "GND",
        9: "V33",
        10: "MODE",
        14: "CS",
        15: "SCK",
        16: "MISO",
        17: "MOSI",
        20: "BOOT1",
        21: "SCL2",
        22: "SDA2",
        23: "GND",
        24: "V33",
        32: "USB_DM",
        33: "USB_DP",
        34: "SWDIO",
        35: "GND",
        36: "V33",
        37: "SWCLK",
        44: "BOOT0",
        47: "GND",
        48: "V33",
    }
    a, b = (42, 43) if pin_choice == "PB6/PB7" else (45, 46)
    mcu.update({a: "SCL1", b: "SDA1"})
    put("MCU", "U1", mcu, 620, 535, 48.25, 14.5)
    put(
        "IMU",
        "U4",
        ["MISO", "GND", "GND", "NC", "V33", "GND", "GND", "V33", "NC", "NC", "NC", "CS", "SCK", "MOSI"],
        920,
        565,
        61.5,
        12.5,
    )
    put("LDO", "U5", ["V5", "GND", "V5", "NC", "V33"], 355, 285, 38, 5)
    put("XTAL", "Y1", ["OSC_I", "GND", "OSC_O", "GND"], 225, 580, 40, 14)
    put(
        "USB",
        "J1",
        {
            "A1B12": "GND",
            "B1A12": "GND",
            "A4B9": "VBUS",
            "B4A9": "VBUS",
            "A5": "CC1",
            "B5": "CC2",
            "A6": "USB_DP",
            "B6": "USB_DP",
            "A7": "USB_DM",
            "B7": "USB_DM",
            1: "GND",
            2: "GND",
            3: "GND",
            4: "GND",
        },
        110,
        275,
        48.25,
        5.24,
    )
    put("PTC", "F1", ["VBUS", "V5"], 235, 285, 40.8, 8.65)
    put("SWD", "J2", ["V33", "SWDIO", "SWCLK", "GND"], 950, 715, 84, 4)
    for k, (net, rail, x) in enumerate(
        [("NRST", "GND", 7), ("BOOT0", "V33", 17), ("MODE", "GND", 27)], 1
    ):
        put("KEY", "SW" + str(k), [net, rail, net, rail], k * 140, 765, x, 4)
    for side in range(2):
        prefix = "LR"[side]
        n = str(side + 1)
        drv = {1: "GND", 26: "SCL" + n, 27: "SDA" + n, 28: "V5"}
        drv.update({2 + i: f"{prefix}C{i}" for i in range(8)})
        drv.update({25 - i: f"{prefix}R{i}" for i in range(16)})
        put("DRIVER", "U" + str(side + 2), drv, 170, 475, 16 + 64.5 * side, 14.5, side + 2)
        for row in range(8):
            for col in range(16):
                index = row * 32 + col + 16 * side
                put(
                    "LED",
                    f"D{index + 1}",
                    [f"{prefix}C{row}", f"{prefix}R{col}"],
                    400 + col * 120,
                    800 - row * 100,
                    3.3 + 2.9 * (16 * side + col),
                    46.25 - row * 2.75,
                    side + 2,
                )
    for (sheet, net), points in taps.items():
        if len(points) != (16 if net[1] == "C" else 8):
            raise ValueError("Incomplete LED bus " + net)
        sch["wires"].append(dict(sheet=sheet, net=net, points=points, label=True))
    resistors = [
        ("SCL1", "V5", 31, 16),
        ("SDA1", "V5", 31, 18),
        ("SCL2", "V5", 67, 16),
        ("SDA2", "V5", 67, 18),
        ("CC1", "GND", 42, 3),
        ("CC2", "GND", 54.7, 3),
        ("BOOT0", "GND", 32.5, 4),
        ("BOOT1", "GND", 32.5, 6),
    ]
    for i, (net, rail, x, y) in enumerate(resistors):
        put(
            "R_PULL" if i < 4 else "R_CC" if i < 6 else "R_BOOT",
            f"R{i + 1}",
            [net, rail],
            70 + (i % 4) * 115,
            420 + (i // 4) * 70,
            x,
            y,
        )
    caps = [
        ("V33", 42, 17),
        ("V33", 47, 20.9),
        ("V33", 54.3, 16),
        ("V33", 55.4, 11.5),
        ("V33", 58, 12),
        ("V33", 58, 14),
        ("V5", 27, 18),
        ("V5", 92, 18),
        ("NRST", 36, 11),
        ("V33", 44, 20),
        ("V5", 35, 5),
        ("V33", 41, 5.4),
        ("V33", 59, 9),
        ("V5", 27.8, 10.5),
        ("V5", 92.3, 10.5),
        ("V5", 35.5, 8.5),
        ("OSC_I", 38, 17),
        ("OSC_O", 42, 11),
    ]
    for i, (net, x, y) in enumerate(caps):
        role = "C_100N" if i < 10 else "C_1U" if i < 13 else "C_10U" if i < 16 else "C_XTAL"
        put(role, f"C{i + 1}", [net, "GND"], 100 + (i % 9) * 115, 80 + (i // 9) * 70, x, y)
    return result, components
