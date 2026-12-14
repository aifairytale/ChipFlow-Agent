"""节点 3 器件标准化：候选目录、库存 / SMT 过滤、降额与评分。

对应 `docs/ChipFlow-开发计划.md` 3.4 节 ①：

    JLC SMT 选型接口 + LCSC 产品详情 + eda.js 官方库器件名
    → component_catalog.json（脚本预生成，agent 只从候选短名单里选）

本模块只做确定性数据工作：
- 归一化 JLC / LCSC 字段；
- 按 kind / 值 / 封装 / 库存 / SMT 过滤；
- 套降额硬规则（电容耐压、电感饱和电流、电阻功率、二极管耐压电流）；
- 打分排序，最多保留 `max_candidates` 个候选。

它不调用模型、不写 design.json；选择由 `component_select.py` 完成。
网络失败只让“该 part 无候选”，不静默编造料号。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from urllib import error as urllib_error
from urllib import request as urllib_request

JLC_SEARCH_ENDPOINT = (
    "https://jlcpcb.com/api/overseas-pcb-order/v1/"
    "shoppingCart/smtGood/selectSmtComponentList"
)
LCSC_DETAIL_ENDPOINT = "https://wmsc.lcsc.com/ftps/wm/product/detail"
DEFAULT_CACHE_TTL_SECONDS = 7 * 24 * 3600
# 被动件最低库存（已授权放宽到 2；候选库存不足时换用短名单里库存更充足的候选）。
DEFAULT_MIN_STOCK = 2
DEFAULT_MAIN_IC_MIN_STOCK = 1
DEFAULT_QUANTITY = 10
DEFAULT_MAX_CANDIDATES = 8
DEFAULT_HTTP_TIMEOUT_SECONDS = 20
DEFAULT_EDA_TIMEOUT_SECONDS = 240

_LCSC_RE = re.compile(r"^C\d{4,10}$", re.IGNORECASE)
_NC_RE = re.compile(r"^(NC|DNC\d*|N/C)$", re.IGNORECASE)
_GEOMETRY_KEYS = {"sch", "pcb", "board"}
_VALUE_RE = re.compile(
    r"^\s*\d+(?:\.\d+)?\s*[a-zA-ZµμΩ]*"
    r"(?:\s*/\s*\d+(?:\.\d+)?\s*[a-zA-ZµμΩ]*)?\s*$"
)

# 封装族：同族才允许改封装；主 IC 不换封装。
_CHIP_SIZES = ["0402", "0603", "0805", "1206", "1210", "1812", "2010", "2512"]


class CatalogError(RuntimeError):
    """候选目录无法生成（网络 / 接口 / 数据格式）。"""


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


def normalize_lcsc(value: object) -> str | None:
    text = str(value or "").strip().upper()
    return text if _LCSC_RE.match(text) else None


def _walk_keys(value: object) -> set[str]:
    keys: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            keys.add(str(key).lower())
            keys |= _walk_keys(item)
    elif isinstance(value, list):
        for item in value:
            keys |= _walk_keys(item)
    return keys


def geometry_keys(value: object) -> set[str]:
    return _walk_keys(value) & _GEOMETRY_KEYS


# ---------------------------------------------------------------------------
# 工程记数法解析
# ---------------------------------------------------------------------------
_SI_MULTIPLIERS = {
    "p": 1e-12,
    "n": 1e-9,
    "u": 1e-6,
    "µ": 1e-6,
    "μ": 1e-6,
    "m": 1e-3,
    "r": 1.0,
    "R": 1.0,
    "": 1.0,
    "k": 1e3,
    "K": 1e3,
    "M": 1e6,
    "G": 1e9,
}

_NUMBER_RE = re.compile(
    r"^\s*(?:[±~<>]=?\s*)?(-?\d+(?:\.\d+)?)\s*"
    r"([pnumkKMGRrµμ]?)\s*(\d+)?\s*([A-Za-zΩ%]*)\s*$"
)


def parse_quantity(text: object) -> float | None:
    """把 `90.9k` / `4k7` / `0R1` / `22uF` / `100mW` 解析成基本单位的数值。

    返回 None 表示不是可解析的数量（如 `LED Red`、`-`）。
    """
    if isinstance(text, bool):
        return None
    if isinstance(text, (int, float)):
        return float(text)
    if not isinstance(text, str):
        return None
    match = _NUMBER_RE.match(text.strip())
    if not match:
        return None
    number = float(match.group(1))
    suffix = match.group(2) or ""
    decimals = match.group(3)
    if decimals:
        # 4k7 → 4.7k；0R1 → 0.1R
        number = float(f"{match.group(1)}.{decimals}")
    return number * _SI_MULTIPLIERS.get(suffix, 1.0)


def parse_value_with_rating(text: object) -> tuple[str, str]:
    """拆分 `10uH/0.5A` → (`10uH`, `0.5A`)；没有斜杠时第二项为空。"""
    raw = str(text or "").strip()
    if "/" not in raw:
        return raw, ""
    value, rating = raw.split("/", 1)
    return value.strip(), rating.strip()


def value_is_parseable(value: object) -> bool:
    """参数值必须是“数字 + 可选单位”（如 100k / 10uF / 4.7uH/0.5A）。"""
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return value > 0
    if not isinstance(value, str):
        return False
    return bool(_VALUE_RE.match(value))


def _same_quantity(left: float | None, right: float | None, rel: float = 1e-3) -> bool:
    if left is None or right is None:
        return False
    if left == right == 0:
        return True
    return abs(left - right) <= max(abs(left), abs(right)) * rel


# ---------------------------------------------------------------------------
# 封装归一化
# ---------------------------------------------------------------------------
def package_key(value: object) -> str:
    text = str(value or "").strip().upper()
    if not text:
        return ""
    text = re.sub(r"\s+", "", text)
    match = re.match(r"^(?:LED|R|C|L)(\d{4})$", text)
    if match:
        return match.group(1)
    match = re.match(r"^(SMA|SMB|SMC)\b", text)
    if match:
        return match.group(1)
    text = text.split("(")[0]
    return text


def package_family(package: str) -> str:
    key = package_key(package)
    if key in _CHIP_SIZES:
        return "chip"
    if key.startswith("SOT"):
        return "sot"
    if key.startswith(("SOP", "SOIC", "TSSOP", "SSOP", "DFN", "QFN", "QFP", "LQFP")):
        return "ic"
    if key in {"SMA", "SMB", "SMC", "SOD123", "SOD323", "SOD523"}:
        return "diode"
    if key.startswith("LED"):
        return "led"
    return key or ""


def package_rank(package: str) -> int:
    key = package_key(package)
    if key in _CHIP_SIZES:
        return _CHIP_SIZES.index(key) + 1
    if key.startswith("SOT"):
        return 2
    if key.startswith(("SOP", "SOIC", "TSSOP", "SSOP")):
        return 3
    if key.startswith(("DFN", "QFN", "QFP", "LQFP")):
        return 4
    if key in {"SMA", "SMB", "SMC"}:
        return {"SMA": 1, "SMB": 2, "SMC": 3}[key]
    return 5


def compatible_packages(package: str) -> list[str]:
    """同功能族允许的封装变化；主 IC 不在这里（由调用方锁定）。"""
    key = package_key(package)
    if key in _CHIP_SIZES:
        index = _CHIP_SIZES.index(key)
        # 只允许同尺寸或更大（更小会让功率/耐压更差）。
        return _CHIP_SIZES[index:]
    if key in {"SMA", "SMB", "SMC"}:
        order = ["SMA", "SMB", "SMC"]
        return order[order.index(key):]
    return [key] if key else []


def package_preset(package: str, kind: str) -> str | None:
    """把 JLC 封装映射到 skill 的离线预设名（仅离线模式使用）。"""
    key = package_key(package)
    if key in {"0402", "0603", "0805", "1206"}:
        prefix = {
            "resistor": "R",
            "capacitor": "C",
            "inductor": "L",
            "led": "LED",
        }.get(kind)
        return f"{prefix}{key}" if prefix else None
    if key == "SMA":
        return "SMA"
    return None


# ---------------------------------------------------------------------------
# 属性读取
# ---------------------------------------------------------------------------
def normalize_attributes(raw: object) -> dict[str, str]:
    attrs: dict[str, str] = {}
    if isinstance(raw, dict):
        for key, value in raw.items():
            if value is not None and str(value).strip():
                attrs[str(key).strip()] = str(value).strip()
        return attrs
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                name = (
                    item.get("attribute_name_en")
                    or item.get("paramNameEn")
                    or item.get("name")
                )
                value = (
                    item.get("attribute_value_name")
                    or item.get("paramValueEn")
                    or item.get("value")
                )
                if name and value is not None and str(value).strip():
                    attrs[str(name).strip()] = str(value).strip()
    return attrs


def _attr_value(attrs: dict[str, str], *needles: str) -> str:
    for name, value in attrs.items():
        lower = name.lower()
        if all(needle.lower() in lower for needle in needles):
            if value and value.strip() not in {"-", "—", "N/A"}:
                return value.strip()
    return ""


def _max_voltage(attrs: dict[str, str]) -> float | None:
    values: list[float] = []
    for name, raw in attrs.items():
        lower = name.lower()
        if "voltage" not in lower or "temperature" in lower:
            continue
        parsed = parse_quantity(raw)
        if parsed is not None:
            values.append(abs(parsed))
    return max(values) if values else None


def _power_watts(attrs: dict[str, str]) -> float | None:
    for name, raw in attrs.items():
        lower = name.lower()
        if "power" in lower:
            parsed = parse_quantity(raw)
            if parsed is not None:
                return abs(parsed)
    return None


def _saturation_current(attrs: dict[str, str]) -> float | None:
    for name, raw in attrs.items():
        lower = name.lower()
        if "saturation" in lower or "isat" in lower:
            parsed = parse_quantity(raw)
            if parsed is not None:
                return abs(parsed)
    return None


def _reverse_voltage(attrs: dict[str, str]) -> float | None:
    for name, raw in attrs.items():
        lower = name.lower()
        if ("reverse" in lower or "standoff" in lower) and "voltage" in lower:
            parsed = parse_quantity(raw)
            if parsed is not None:
                return abs(parsed)
    return _max_voltage(attrs)


def _forward_current(attrs: dict[str, str]) -> float | None:
    for name, raw in attrs.items():
        lower = name.lower()
        if "current" in lower and ("forward" in lower or "rectified" in lower):
            parsed = parse_quantity(raw)
            if parsed is not None:
                return abs(parsed)
    return None


# ---------------------------------------------------------------------------
# 降额
# ---------------------------------------------------------------------------
@dataclass(slots=True)
class DeratingResult:
    status: str  # pass / fail / unknown / not_applicable
    checks: list[str]
    reason: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "checks": list(self.checks),
            "reason": self.reason,
        }


def _net_voltage_map(
    design: dict[str, Any], spec: dict[str, Any], requirement: str
) -> dict[str, float | None]:
    """从需求 / 手册 / 网络名推导每个电源网的标称电压；推导不出写 None。"""
    part = spec.get("part") or {}
    vin = spec.get("vin") or {}
    vout = spec.get("vout") or {}
    vref = vout.get("vref")
    vin_max = float(vin.get("max") or 0) or None
    vin_min = float(vin.get("min") or 0) or None
    vin_nominal = _parse_nominal_input(requirement) or vin_max or vin_min
    vout_voltage = float(vout.get("fixed") or 0) or None
    if vout_voltage is None:
        vout_voltage = _parse_nominal_output(requirement)
    if vout_voltage is None and vref:
        # 可调输出：用分压比反推（只在能算出来时用，不猜）。
        vout_voltage = _vout_from_divider(design, float(vref))

    nets: list[str] = [str(net) for net in (design.get("powers") or {})]
    for part in design.get("parts") or []:
        if not isinstance(part, dict):
            continue
        for raw in (part.get("pins") or {}).values():
            text = str(raw or "").strip()
            if text and text not in nets:
                nets.append(text)

    values: dict[str, float | None] = {}
    for name in nets:
        upper = name.upper()
        numeric = _voltage_from_net_name(name)
        if numeric is not None:
            values[name] = numeric
        elif "GND" in upper or "AGND" in upper or "PGND" in upper:
            values[name] = 0.0
        elif upper in {"VIN", "VCC", "VBUS", "VDD", "INPUT", "V_SUPPLY"}:
            values[name] = vin_nominal
        elif upper in {"VOUT", "OUT", "VOUT_5V"} and vout_voltage is not None:
            values[name] = vout_voltage
        elif upper in {"FB", "VFB", "FEEDBACK"}:
            values[name] = float(vref) if vref else None
        elif upper in {"BST", "BOOT", "SW", "SW_PHASE", "PHASE", "LX"}:
            candidates = [value for value in (vin_nominal, vout_voltage) if value]
            values[name] = max(candidates) if candidates else None
        elif upper in {"EN", "SS", "PG", "PGOOD"}:
            candidates = [value for value in (vin_nominal, vout_voltage) if value]
            values[name] = max(candidates) if candidates else None
        elif upper in {"COMP", "COMP_RC", "FREQ"}:
            # 补偿 / 设频节点不是功率网，不要求真实工作电压；按输出电压做保守降额
            #（COMP 内部钳位约 2.6V）。推导不出输出时退回输入电压，避免漏掉耐压校验。
            values[name] = vout_voltage if vout_voltage is not None else vin_nominal
        else:
            values[name] = None
    return values


def _voltage_from_net_name(name: str) -> float | None:
    match = re.match(r"^(\d+(?:\.\d+)?)V(\d*)$", name.strip().upper())
    if not match:
        return None
    whole = match.group(1)
    decimals = match.group(2)
    if decimals:
        return float(f"{whole}.{decimals}")
    return float(whole)


def _parse_nominal_input(requirement: str) -> float | None:
    text = requirement or ""
    patterns = [
        r"(?:输入|input)\D{0,6}(\d+(?:\.\d+)?)\s*V",
        r"(\d+(?:\.\d+)?)\s*V\s*(?:转|to|→|->|~)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return float(match.group(1))
    return None


def _parse_nominal_output(requirement: str) -> float | None:
    text = requirement or ""
    patterns = [
        r"(?:输出|output)\D{0,6}(\d+(?:\.\d+)?)\s*V",
        r"(?:转|to|→|->)\s*(\d+(?:\.\d+)?)\s*V",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return float(match.group(1))
    return None


def _vout_from_divider(design: dict[str, Any], vref: float) -> float | None:
    expect = design.get("expect") or {}
    for item in expect.get("divider") or []:
        if not isinstance(item, dict):
            continue
        ratio = item.get("ratio")
        if isinstance(ratio, (int, float)) and 0 < float(ratio) <= 1:
            return vref / float(ratio)
    return None


def _part_net_voltages(
    part: dict[str, Any], net_voltages: dict[str, float | None]
) -> tuple[list[float], list[str]]:
    nets: list[str] = []
    for raw in (part.get("pins") or {}).values():
        text = str(raw or "").strip()
        if not text or _NC_RE.match(text):
            continue
        if text not in nets:
            nets.append(text)
    known: list[float] = []
    unknown: list[str] = []
    for net in nets:
        value = net_voltages.get(net)
        if value is None:
            unknown.append(net)
        else:
            known.append(float(value))
    return known, unknown


def check_derating(
    part: dict[str, Any],
    candidate: dict[str, Any],
    *,
    kind: str,
    net_voltages: dict[str, float | None],
    spec: dict[str, Any],
) -> DeratingResult:
    """按计划 3.4 ② 的硬规则判断候选；数据不足返回 unknown，不按经验值补。"""
    attrs = normalize_attributes(candidate.get("attributes"))
    checks: list[str] = []

    if kind in {"ic", "connector", "other", "transistor"}:
        return DeratingResult("not_applicable", ["主 IC / 连接器不做器件级降额"])

    if kind == "led":
        return DeratingResult("not_applicable", ["LED 只做库存 / 封装 / 料号校验"])

    if kind in {"resistor", "capacitor", "inductor", "diode"}:
        known, unknown = _part_net_voltages(part, net_voltages)
        if unknown:
            return DeratingResult(
                "unknown",
                checks,
                f"无法确定网络电压：{', '.join(unknown)}",
            )

    if kind == "capacitor":
        rated = _max_voltage(attrs)
        if rated is None:
            return DeratingResult("unknown", checks, "候选属性缺额定电压")
        working = max(known) if known else None
        if working is None:
            return DeratingResult("unknown", checks, "无法确定电容工作电压")
        checks.append(f"工作电压 {working:g} V，额定 {rated:g} V，要求 ≥2×")
        if rated + 1e-12 < 2 * working:
            return DeratingResult(
                "fail", checks, f"耐压不足：{rated:g} V < 2×{working:g} V"
            )
        return DeratingResult("pass", checks)

    if kind == "resistor":
        value, _rating = parse_value_with_rating(part.get("value"))
        resistance = parse_quantity(value)
        if resistance is None or resistance <= 0:
            return DeratingResult("unknown", checks, f"阻值不可解析：{value!r}")
        rated = _power_watts(attrs)
        if rated is None:
            return DeratingResult("unknown", checks, "候选属性缺额定功率")
        if len(known) < 2:
            return DeratingResult("unknown", checks, "电阻两端网络电压不足")
        voltage = abs(max(known) - min(known))
        actual = voltage * voltage / resistance
        checks.append(
            f"压差 {voltage:g} V / {resistance:g} Ω = {actual * 1000:.3g} mW，"
            f"额定 {rated * 1000:.3g} mW，要求 ≥2×"
        )
        if rated + 1e-15 < 2 * actual:
            return DeratingResult(
                "fail",
                checks,
                f"功率不足：{rated * 1000:.3g} mW < 2×{actual * 1000:.3g} mW",
            )
        return DeratingResult("pass", checks)

    if kind == "inductor":
        isat = _saturation_current(attrs)
        if isat is None:
            return DeratingResult("unknown", checks, "候选属性缺饱和电流 Isat")
        iout = spec.get("iout") or {}
        peak = float(iout.get("max") or 0) or None
        if peak is None:
            _value, rating = parse_value_with_rating(part.get("value"))
            peak = parse_quantity(rating)
        if peak is None:
            return DeratingResult("unknown", checks, "无法确定电感峰值电流")
        checks.append(f"峰值电流按 {peak:g} A，Isat {isat:g} A，要求 ≥1.3×")
        if isat + 1e-12 < 1.3 * peak:
            return DeratingResult(
                "fail", checks, f"饱和电流不足：{isat:g} A < 1.3×{peak:g} A"
            )
        return DeratingResult("pass", checks)

    if kind == "diode":
        vr = _reverse_voltage(attrs)
        if vr is None:
            return DeratingResult("unknown", checks, "候选属性缺反向耐压")
        working = max(known) if known else None
        if working is None:
            return DeratingResult("unknown", checks, "无法确定二极管反向电压")
        checks.append(f"反向电压 {working:g} V，耐压 {vr:g} V，要求 ≥1.5×")
        if vr + 1e-12 < 1.5 * working:
            return DeratingResult(
                "fail", checks, f"反向耐压不足：{vr:g} V < 1.5×{working:g} V"
            )
        current = _forward_current(attrs)
        iout = spec.get("iout") or {}
        peak = float(iout.get("max") or 0) or None
        if current is not None and peak is not None:
            checks.append(f"正向电流 {peak:g} A，额定 {current:g} A，要求 ≥1.5×")
            if current + 1e-12 < 1.5 * peak:
                return DeratingResult(
                    "fail", checks, f"正向电流不足：{current:g} A < 1.5×{peak:g} A"
                )
        return DeratingResult("pass", checks)

    return DeratingResult("not_applicable", checks)


# ---------------------------------------------------------------------------
# 条目归一化 / 过滤 / 评分
# ---------------------------------------------------------------------------
def _price_at_quantity(row: dict[str, Any], quantity: int) -> float | None:
    prices = row.get("componentPrices") or []
    best: float | None = None
    for price in prices:
        if not isinstance(price, dict):
            continue
        try:
            start = int(price.get("startNumber") or 1)
            end = int(price.get("endNumber") or -1)
            value = float(price.get("productPrice"))
        except (TypeError, ValueError):
            continue
        if quantity >= start and (end < 0 or quantity <= end):
            return value
        if quantity < start and best is None:
            best = value
    if best is not None:
        return best
    values = [
        float(price.get("productPrice"))
        for price in prices
        if isinstance(price, dict) and price.get("productPrice") is not None
    ]
    return min(values) if values else None


def _normalize_jlc_row(row: dict[str, Any], *, quantity: int) -> dict[str, Any] | None:
    lcsc = normalize_lcsc(row.get("componentCode"))
    if lcsc is None:
        return None
    library = str(row.get("componentLibraryType") or "").strip().lower()
    try:
        stock = int(row.get("stockCount") or 0)
    except (TypeError, ValueError):
        stock = 0
    return {
        "lcsc": lcsc,
        "mpn": str(row.get("componentModelEn") or row.get("componentModel") or ""),
        "package": package_key(
            row.get("componentSpecificationEn") or row.get("encapsulationNumber")
        ),
        "package_raw": str(row.get("componentSpecificationEn") or ""),
        "kind_text": " ".join(
            str(row.get(key) or "")
            for key in ("componentTypeEn", "firstSortName", "componentName")
        ),
        "component_library_type": library,
        "stock": stock,
        "unit_price": _price_at_quantity(row, quantity),
        "attributes": normalize_attributes(row.get("attributes")),
        "preferred": bool(row.get("preferredComponentFlag")),
        "smt": library in {"base", "expand"}
        and not str(row.get("noBuyReason") or "").strip(),
        "no_buy_reason": str(row.get("noBuyReason") or ""),
        "brand": str(row.get("componentBrandEn") or ""),
        "description": str(row.get("describe") or ""),
        "official_name": None,
    }


def _row_matches_kind(candidate: dict[str, Any], kind: str) -> bool:
    text = candidate["kind_text"].lower()
    if kind == "resistor":
        return "resistor" in text and "thermistor" not in text and "network" not in text
    if kind == "capacitor":
        return "capacitor" in text and "supercapacitor" not in text
    if kind == "inductor":
        return any(word in text for word in ("inductor", "coil", "choke"))
    if kind == "diode":
        return (
            any(word in text for word in ("diode", "rectifier", "schottky"))
            and "led" not in text
            and "emitting" not in text
        )
    if kind == "led":
        return "led" in text or "emitting diode" in text
    if kind == "connector":
        return any(
            word in text
            for word in ("connector", "header", "terminal", "receptacle", "usb")
        )
    if kind == "transistor":
        return any(word in text for word in ("transistor", "mosfet", "bjt"))
    return True


def _value_matches(
    kind: str, design_value: str, candidate: dict[str, Any]
) -> tuple[bool, bool]:
    """返回 (是否匹配, 是否真的校验过)。

    属性缺失时放行但标记未校验；属性存在且不一致才拒绝。
    """
    attrs = candidate["attributes"]
    design_token, _ = parse_value_with_rating(design_value)
    target = parse_quantity(design_token)
    if target is None:
        return True, False

    if kind == "resistor":
        raw = _attr_value(attrs, "resistance")
    elif kind == "capacitor":
        raw = _attr_value(attrs, "capacitance")
    elif kind == "inductor":
        raw = _attr_value(attrs, "inductance")
    else:
        return True, False

    if not raw:
        return True, False
    return _same_quantity(parse_quantity(raw), target), True


def _candidate_score(
    candidate: dict[str, Any],
    *,
    design_package: str,
    min_stock: int,
    package_changed: bool,
) -> float:
    score = 0.0
    if candidate["component_library_type"] != "base":
        score += 100
    if candidate["stock"] < min_stock:
        score += 0.01 * (min_stock - candidate["stock"])
    if candidate["unit_price"] is not None:
        score += float(candidate["unit_price"])
    score += 0.05 * package_rank(candidate["package"])
    if candidate["preferred"]:
        score -= 0.5
    if package_changed:
        score += 0.2
    return round(score, 6)


def _infer_kind(part: dict[str, Any], *, ic_ref: str, spec: dict[str, Any]) -> str:
    part_id = str(part.get("id") or "")
    if part_id == ic_ref:
        return "ic"
    symbol = part.get("symbol")
    if isinstance(symbol, str):
        symbol_upper = symbol.strip().upper()
        symbol_map = {
            "RES": "resistor",
            "CAP": "capacitor",
            "IND": "inductor",
            "DIODE": "diode",
            "LED": "led",
            "TEST_POINT": "other",
        }
        if symbol_upper in symbol_map:
            return symbol_map[symbol_upper]
    for component in (spec.get("app_circuit") or {}).get("components") or []:
        if isinstance(component, dict) and str(component.get("ref")) == part_id:
            kind = str(component.get("kind") or "").strip().lower()
            if kind:
                return kind
    upper = part_id.upper()
    if upper.startswith("LED"):
        return "led"
    if upper.startswith(("CN", "CON", "J", "P")):
        return "connector"
    if upper.startswith(("Q", "MOS")):
        return "transistor"
    if upper.startswith("R"):
        return "resistor"
    if upper.startswith("C"):
        return "capacitor"
    if upper.startswith("L"):
        return "inductor"
    if upper.startswith("D"):
        return "diode"
    if upper.startswith("U"):
        return "ic"
    return "other"


def _infer_package(part: dict[str, Any], *, kind: str, spec: dict[str, Any]) -> str:
    footprint = part.get("footprint")
    if isinstance(footprint, str) and footprint.strip():
        return package_key(footprint)
    if isinstance(footprint, dict):
        auto = footprint.get("auto")
        pins = footprint.get("pins")
        if auto:
            text = str(auto).strip().upper()
            if pins:
                text = f"{text}{int(pins)}"
            return package_key(text)
        name = footprint.get("name")
        if name:
            return package_key(name)
    description = " ".join(
        str(value)
        for value in (
            (spec.get("part") or {}).get("description"),
            (spec.get("part") or {}).get("mfr_pn"),
            part.get("value"),
        )
        if value
    ).upper()
    for package in (
        "TSSOP",
        "SSOP",
        "SOIC",
        "SOP",
        "SOT-583",
        "SOT583",
        "SOT-223",
        "SOT-23-6",
        "SOT-23-5",
        "SOT-23",
        "DFN",
        "QFN",
        "QFP",
    ):
        if package in description:
            return package_key(package)
    return ""


def _query_keywords(kind: str, design_value: str) -> list[str]:
    value, _rating = parse_value_with_rating(design_value)
    value = value or design_value
    keywords = [value] if value else []
    quantity = parse_quantity(value)
    if kind == "capacitor" and quantity is not None and 0 < quantity < 1e-6:
        nano = quantity / 1e-9
        text = f"{nano:.6g}nF"
        if text not in keywords:
            keywords.append(text)
    if kind == "inductor" and quantity is not None and 0 < quantity < 1e-6:
        nano = quantity / 1e-9
        text = f"{nano:.6g}nH"
        if text not in keywords:
            keywords.append(text)
    return keywords


# ---------------------------------------------------------------------------
# 缓存 + 在线客户端
# ---------------------------------------------------------------------------
class JsonCache:
    """简单的 JSON 文件缓存（7 天 TTL），读写原子化。"""

    def __init__(self, path: Path | None, *, ttl_seconds: int) -> None:
        self.path = Path(path) if path else None
        self.ttl_seconds = ttl_seconds

    def _load(self) -> dict[str, Any]:
        if self.path is None or not self.path.is_file():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def get(self, key: str) -> Any | None:
        data = self._load()
        entry = data.get(key)
        if not isinstance(entry, dict):
            return None
        fetched_at = float(entry.get("fetched_at") or 0)
        if time.time() - fetched_at > self.ttl_seconds:
            return None
        return entry.get("value")

    def set(self, key: str, value: Any) -> None:
        if self.path is None:
            return
        data = self._load()
        data[key] = {"fetched_at": time.time(), "value": value}
        cutoff = time.time() - self.ttl_seconds
        data = {
            name: entry
            for name, entry in data.items()
            if isinstance(entry, dict) and float(entry.get("fetched_at") or 0) >= cutoff
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
        tmp.replace(self.path)


class LiveCatalogClient:
    """真实数据源：JLC SMT 选型接口 + LCSC 产品详情 + eda.js pins 批量解析。"""

    def __init__(
        self,
        *,
        cache_dir: str | Path | None = None,
        cache_ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
        http_timeout: int = DEFAULT_HTTP_TIMEOUT_SECONDS,
        eda_base: str | Path | None = None,
        eda_timeout: int = DEFAULT_EDA_TIMEOUT_SECONDS,
    ) -> None:
        cache_root = Path(cache_dir) if cache_dir else None
        self._jlc_cache = JsonCache(
            cache_root / "jlc_components.json" if cache_root else None,
            ttl_seconds=cache_ttl_seconds,
        )
        self._lcsc_cache = JsonCache(
            cache_root / "lcsc_details.json" if cache_root else None,
            ttl_seconds=cache_ttl_seconds,
        )
        self._eda_cache = JsonCache(
            cache_root / "eda_devices.json" if cache_root else None,
            ttl_seconds=cache_ttl_seconds,
        )
        self.http_timeout = http_timeout
        self.eda_base = Path(eda_base) if eda_base else _default_skill_dir()
        self.eda_timeout = eda_timeout
        self.last_error = ""

    # -- HTTP -------------------------------------------------------------
    def _read_json(self, url: str, *, data: bytes | None = None) -> dict[str, Any]:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ChipFlow/0.1",
            "Accept": "application/json",
        }
        if data is not None:
            headers["Content-Type"] = "application/json"
        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                request = urllib_request.Request(
                    url, data=data, headers=headers, method="POST" if data else "GET"
                )
                with urllib_request.urlopen(
                    request, timeout=self.http_timeout
                ) as response:
                    raw = response.read()
                payload = json.loads(raw.decode("utf-8", errors="replace"))
                if not isinstance(payload, dict):
                    raise CatalogError("接口返回的 JSON 顶层不是对象")
                return payload
            except (
                urllib_error.URLError,
                urllib_error.HTTPError,
                TimeoutError,
                json.JSONDecodeError,
            ) as exc:
                last_exc = exc
                if attempt == 0:
                    time.sleep(0.5)
        raise CatalogError(f"请求失败：{url}（{last_exc}）") from last_exc

    def jlc_search(
        self,
        keyword: str,
        *,
        specification: str = "",
        page_size: int = 50,
    ) -> list[dict[str, Any]]:
        keyword = keyword.strip()
        if not keyword:
            return []
        cache_key = hashlib.sha1(
            f"jlc|{keyword}|{specification}|{page_size}".encode("utf-8")
        ).hexdigest()
        cached = self._jlc_cache.get(cache_key)
        if isinstance(cached, list):
            return cached
        body = {
            "keyword": keyword,
            "preferredComponentFlagCheck": False,
            "componentLibraryTypeCheck": True,
            "currentPage": 1,
            "pageSize": page_size,
            "searchSource": "search",
            "componentAttributes": [],
            "componentLibraryType": "",
            "preferredComponentFlag": False,
            "stockFlag": None,
            "stockSort": None,
            "componentBrand": None,
            "componentSpecification": specification or None,
        }
        payload = self._read_json(
            JLC_SEARCH_ENDPOINT,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        )
        data = payload.get("data") or {}
        page = data.get("componentPageInfo") or {}
        rows = page.get("list") or []
        if not isinstance(rows, list):
            rows = []
        self._jlc_cache.set(cache_key, rows)
        return rows

    def lcsc_detail(self, lcsc: str) -> dict[str, Any] | None:
        code = normalize_lcsc(lcsc)
        if code is None:
            return None
        cached = self._lcsc_cache.get(code)
        if isinstance(cached, dict):
            return cached
        try:
            payload = self._read_json(f"{LCSC_DETAIL_ENDPOINT}?productCode={code}")
        except CatalogError:
            return None
        result = payload.get("result")
        if not isinstance(result, dict) or not result:
            return None
        self._lcsc_cache.set(code, result)
        return result

    # -- EDA --------------------------------------------------------------
    def resolve_devices(
        self, lcscs: Iterable[str], *, chunk_size: int = 40
    ) -> dict[str, dict[str, Any] | None]:
        """用 `eda.js pins --batch` 一次解析多个 LCSC 的官方库器件名与引脚。

        客户端不可用时返回空字典并设置 `last_error`（节点 3 进入离线模式）。
        """
        codes = [str(code) for code in lcscs if normalize_lcsc(code)]
        result: dict[str, dict[str, Any] | None] = {}
        missing: list[str] = []
        for code in dict.fromkeys(codes):
            cached = self._eda_cache.get(code)
            if cached is not None:
                result[code] = cached if isinstance(cached, dict) else None
            else:
                missing.append(code)
        if not missing:
            return result

        script = self.eda_base / "scripts" / "eda.js"
        if not script.is_file():
            self.last_error = f"找不到 eda.js：{script}"
            for code in missing:
                result[code] = None
            return result

        for start in range(0, len(missing), chunk_size):
            chunk = missing[start : start + chunk_size]
            rows = self._run_eda_batch(chunk, script)
            if rows is None:
                for code in chunk:
                    result[code] = None
                continue
            by_key = {
                str(row.get("key") or ""): row
                for row in rows
                if isinstance(row, dict)
            }
            for code in chunk:
                row = by_key.get(code)
                if not row or row.get("error"):
                    result[code] = None
                    self._eda_cache.set(code, {})
                    continue
                symbol = row.get("symbol") or {}
                pins = symbol.get("pins") if isinstance(symbol, dict) else []
                normalized = {
                    "lcsc": code,
                    "name": str(row.get("name") or ""),
                    "symbol_name": str(row.get("symbolName") or ""),
                    "footprint_name": str(row.get("footprintName") or ""),
                    "designator": str(row.get("designator") or ""),
                    "pin_numbers": [
                        str(pin.get("pinNumber"))
                        for pin in pins or []
                        if isinstance(pin, dict) and pin.get("pinNumber") is not None
                    ],
                    "pin_names": [
                        str(pin.get("pinName"))
                        for pin in pins or []
                        if isinstance(pin, dict) and pin.get("pinName") is not None
                    ],
                }
                result[code] = normalized
                self._eda_cache.set(code, normalized)
        return result

    def _run_eda_batch(
        self, codes: list[str], script: Path
    ) -> list[dict[str, Any]] | None:
        with tempfile.TemporaryDirectory(prefix="chipflow-eda-") as tmp:
            request_path = Path(tmp) / "batch.json"
            request_path.write_text(
                json.dumps(
                    [{"key": code, "lcsc": code} for code in codes],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            output_path = Path(tmp) / "out.json"
            args = [
                "node",
                "scripts/eda.js",
                "pins",
                "--batch",
                str(request_path),
                "--out",
                str(output_path),
            ]
            try:
                result = subprocess.run(
                    args,
                    cwd=str(self.eda_base),
                    capture_output=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=self.eda_timeout,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                self.last_error = f"eda.js pins --batch 执行失败：{exc}"
                return None
            if result.returncode != 0 or not output_path.is_file():
                self.last_error = (
                    f"eda.js pins --batch 返回 {result.returncode}，"
                    "EasyEDA 客户端可能未启动"
                )
                return None
            try:
                rows = json.loads(
                    output_path.read_text(encoding="utf-8", errors="replace")
                )
            except (OSError, json.JSONDecodeError) as exc:
                self.last_error = f"eda.js 输出不可解析：{exc}"
                return None
            if not isinstance(rows, list):
                self.last_error = "eda.js pins --batch 输出不是数组"
                return None
            return rows


def _default_skill_dir() -> Path:
    override = os.environ.get("CHIPFLOW_EPRJ3_SKILL")
    if override:
        return Path(override).expanduser().resolve()
    return Path(__file__).resolve().parents[3] / "easyeda-eprj3-skill"


# ---------------------------------------------------------------------------
# 目录生成
# ---------------------------------------------------------------------------
@dataclass(slots=True)
class CatalogOptions:
    min_stock: int = DEFAULT_MIN_STOCK
    main_ic_min_stock: int = DEFAULT_MAIN_IC_MIN_STOCK
    quantity: int = DEFAULT_QUANTITY
    max_candidates: int = DEFAULT_MAX_CANDIDATES
    cache_dir: Path | None = None
    cache_ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS
    eda_base: Path | None = None
    eda_timeout_seconds: int = DEFAULT_EDA_TIMEOUT_SECONDS
    http_timeout_seconds: int = DEFAULT_HTTP_TIMEOUT_SECONDS


def _candidate_reject_reasons(
    candidate: dict[str, Any],
    *,
    min_stock: int,
) -> list[str]:
    reasons: list[str] = []
    if not candidate["smt"]:
        reasons.append("不可 SMT / 已停贴")
    if candidate["stock"] < min_stock:
        reasons.append(f"库存 {candidate['stock']} < {min_stock}")
    if candidate["component_library_type"] not in {"base", "expand"}:
        reasons.append("不在嘉立创 SMT 库")
    return reasons


def _search_candidates(
    client: Any,
    *,
    kind: str,
    design_value: str,
    design_package: str,
    min_stock: int,
    quantity: int,
    max_candidates: int,
    allow_package_change: bool,
    errors: list[str],
) -> tuple[list[dict[str, Any]], list[str]]:
    """查询候选；先按 design 封装查，不够再查同族更大封装。"""
    keyword = _query_keywords(kind, design_value)
    if not keyword:
        return [], ["缺少可查询的值"]
    queries: list[tuple[str, str, bool]] = []
    spec_value = design_package if design_package and kind != "ic" else ""
    for item in keyword:
        queries.append((item, spec_value, False))
        if allow_package_change and kind in {
            "resistor",
            "capacitor",
            "inductor",
            "diode",
            "led",
        } and design_package:
            # 电感功率件通常不在 0603 封装族里；其余被动件也保留同族更大封装，
            # 供“允许改封装”时选择。
            queries.append((item, "", True))

    collected: dict[str, dict[str, Any]] = {}
    reject_reasons: list[str] = []
    for query_keyword, specification, general in queries:
        try:
            rows = client.jlc_search(
                query_keyword, specification=specification, page_size=100
            )
        except Exception as exc:  # noqa: BLE001 - 网络 / 接口错误统一降级
            errors.append(f"查询 {query_keyword!r} 失败：{exc}")
            continue
        for row in rows:
            candidate = _normalize_jlc_row(row, quantity=quantity)
            if candidate is None:
                continue
            lcsc = candidate["lcsc"]
            if lcsc in collected:
                continue
            if not _row_matches_kind(candidate, kind):
                continue
            package = candidate["package"]
            package_changed = bool(design_package) and package != design_package
            if kind == "ic":
                package_changed = False
            if package_changed:
                if not allow_package_change:
                    continue
                allowed = compatible_packages(design_package)
                power_inductor = kind == "inductor" and package.startswith("SMD")
                if not power_inductor and (not allowed or package not in allowed):
                    continue
            matched, verified = _value_matches(kind, design_value, candidate)
            if not matched:
                continue
            reasons = _candidate_reject_reasons(candidate, min_stock=min_stock)
            if reasons:
                reject_reasons.extend(f"{lcsc}: {reason}" for reason in reasons)
                continue
            candidate["package_change"] = (
                {"from": design_package, "to": package}
                if package_changed
                else None
            )
            candidate["kind"] = kind
            candidate["_value_verified"] = verified
            candidate["_general_query"] = general
            collected[lcsc] = candidate
    # 不提前终止：design 封装的短名单可能全是低库存/缺属性的小封装，
    # 必须把同族更大封装的通用查询也跑完，才能满足降额与“允许改封装”。

    candidates = list(collected.values())
    for candidate in candidates:
        candidate["score"] = _candidate_score(
            candidate,
            design_package=design_package,
            min_stock=min_stock,
            package_changed=bool(candidate.get("package_change")),
        )
    candidates.sort(
        key=lambda item: (
            item["score"],
            -item["stock"],
            item["lcsc"],
        )
    )
    return candidates, reject_reasons


def _enrich_missing_attributes(
    client: Any,
    candidates: list[dict[str, Any]],
    *,
    kind: str,
    limit: int = 2,
) -> None:
    """候选完全没有属性时用 LCSC 详情补齐；接口慢/不可用不阻塞。

    只在候选属性整体缺失时补；JLC 短名单自身带属性时不额外发请求，避免
    几十个 LCSC 详情请求拖慢节点。
    """
    for candidate in candidates[:limit]:
        if candidate["attributes"]:
            continue
        detail = client.lcsc_detail(candidate["lcsc"])
        if isinstance(detail, dict):
            merged = normalize_attributes(detail.get("paramVOList"))
            if merged:
                candidate["attributes"] = merged


def build_component_catalog(
    design: dict[str, Any],
    spec: dict[str, Any],
    requirement: str,
    destination: str | Path,
    *,
    ic_ref: str,
    client: Any | None = None,
    options: CatalogOptions | None = None,
) -> dict[str, Any]:
    """为 design.parts 逐件生成候选短名单，写 `component_catalog.json`。

    `client` 需实现 `jlc_search(keyword, *, specification, page_size)` 与
    `lcsc_detail(lcsc)`；测试可注入 fake。返回目录内容。
    """
    options = options or CatalogOptions()
    if geometry_keys(design):
        raise CatalogError(
            "design.json 含有 sch/pcb/board 几何，节点 3 不能继续标准化"
        )
    if client is None:
        client = LiveCatalogClient(
            cache_dir=options.cache_dir,
            cache_ttl_seconds=options.cache_ttl_seconds,
            http_timeout=options.http_timeout_seconds,
            eda_base=options.eda_base,
            eda_timeout=options.eda_timeout_seconds,
        )

    spec_lcsc = normalize_lcsc((spec.get("part") or {}).get("lcsc")) or ""
    net_voltages = _net_voltage_map(design, spec, requirement)
    parts_out: list[dict[str, Any]] = []
    unresolved: list[dict[str, str]] = []

    for part in design.get("parts") or []:
        if not isinstance(part, dict) or not part.get("id"):
            continue
        part_id = str(part["id"])
        kind = _infer_kind(part, ic_ref=ic_ref, spec=spec)
        design_value = str(part.get("value") or "").strip()
        design_package = _infer_package(part, kind=kind, spec=spec)
        locked = part_id == ic_ref
        min_stock = options.main_ic_min_stock if locked else options.min_stock

        if locked:
            if not spec_lcsc:
                unresolved.append(
                    {"part_id": part_id, "reason": "主 IC 缺少 datasheet.part.lcsc"}
                )
                parts_out.append(
                    {
                        "part_id": part_id,
                        "kind": kind,
                        "value": design_value,
                        "package": design_package,
                        "locked": True,
                        "query": "",
                        "candidates": [],
                        "reject_reasons": ["主 IC 缺少 datasheet.part.lcsc"],
                    }
                )
                continue
            keyword = spec_lcsc
            specification = ""
        else:
            keyword = " ".join(_query_keywords(kind, design_value)) or design_value
            specification = design_package

        errors: list[str] = []
        if locked:
            try:
                rows = client.jlc_search(keyword, specification="", page_size=20)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"查询主 IC {keyword} 失败：{exc}")
                rows = []
            candidates = []
            reject_reasons: list[str] = []
            for row in rows:
                candidate = _normalize_jlc_row(row, quantity=options.quantity)
                if candidate is None:
                    continue
                if candidate["lcsc"] != spec_lcsc:
                    continue
                reasons = _candidate_reject_reasons(candidate, min_stock=min_stock)
                if reasons:
                    reject_reasons.extend(f"{candidate['lcsc']}: {reason}" for reason in reasons)
                    continue
                candidate["package_change"] = None
                candidate["kind"] = kind
                candidate["score"] = _candidate_score(
                    candidate,
                    design_package=design_package,
                    min_stock=min_stock,
                    package_changed=False,
                )
                candidates.append(candidate)
            if candidates:
                # 主 IC 的封装以锁定 LCSC 的官方封装为准；inline footprint 只是
                # 节点 3 阶段的结构占位，不应当成“改封装”留痕。
                design_package = candidates[0].get("package") or design_package
        else:
            candidates, reject_reasons = _search_candidates(
                client,
                kind=kind,
                design_value=design_value,
                design_package=design_package,
                min_stock=min_stock,
                quantity=options.quantity,
                max_candidates=options.max_candidates,
                allow_package_change=True,
                errors=errors,
            )
            _enrich_missing_attributes(client, candidates, kind=kind)

        eligible: list[dict[str, Any]] = []
        derating_rejects: list[str] = []
        for candidate in candidates:
            if locked:
                derating = DeratingResult(
                    "not_applicable", ["主 IC 由手册锁定，不做器件级降额"]
                )
            else:
                derating = check_derating(
                    part,
                    candidate,
                    kind=kind,
                    net_voltages=net_voltages,
                    spec=spec,
                )
            candidate["derating"] = derating.as_dict()
            if derating.status in {"pass", "not_applicable"}:
                candidate["eligible"] = True
                eligible.append(candidate)
            else:
                candidate["eligible"] = False
                derating_rejects.append(
                    f"{candidate['lcsc']}: {derating.reason or derating.status}"
                )

        eligible.sort(key=lambda item: (item["score"], -item["stock"], item["lcsc"]))
        eligible = eligible[: options.max_candidates]
        for candidate in eligible:
            candidate.pop("_value_verified", None)
            candidate.pop("_general_query", None)

        if not eligible:
            reason = "没有同时满足库存 / SMT / 封装 / 降额的候选"
            details = reject_reasons[:3] + derating_rejects[:3] + errors[:2]
            if details:
                reason += "：" + "；".join(details)
            unresolved.append({"part_id": part_id, "reason": reason})

        parts_out.append(
            {
                "part_id": part_id,
                "kind": kind,
                "value": design_value,
                "package": design_package,
                "locked": locked,
                "query": keyword,
                "candidates": eligible,
                "reject_reasons": (reject_reasons + derating_rejects + errors)[:10],
            }
        )

    catalog = {
        "generated_at": _now_iso(),
        "lcsc": spec_lcsc,
        "rules": {
            "min_stock": options.min_stock,
            "main_ic_min_stock": options.main_ic_min_stock,
            "quantity": options.quantity,
            "max_candidates": options.max_candidates,
            "cache_ttl_days": round(options.cache_ttl_seconds / 86400, 2),
        },
        "net_voltages": net_voltages,
        "parts": parts_out,
        "unresolved": unresolved,
        "notes": ["库存 / 价格为查询时快照；采购前需人工复核。"],
    }
    _write_json(Path(destination), catalog)
    return catalog
