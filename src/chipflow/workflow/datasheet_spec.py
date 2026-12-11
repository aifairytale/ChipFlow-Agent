"""节点 2 的结构化数据模型与验收规则。

`datasheet.json` 的字段与节点 2 设计文档（docs/node2-datasheet-extraction.md）
2.1 节的 schema 一一对应；本模块只做“结构 + 硬规则”校验，不读 PDF、不调模型。

设计要点：
- `extra="forbid"`：agent 多写字段直接判失败，避免下游拿到未约定字段；
- 必填字段缺失时 pydantic 会报错，节点 2 用错误清单触发一次重试；
- `missing[]` / `conflicts[]` 允许存在，但未清空时由节点 2 硬停“举手”，
  而不是在这里悄悄修正。
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

Topology = Literal["buck", "boost", "buck-boost", "ldo", "other"]
PinType = Literal["passive", "input", "output", "power", "ground", "nc"]
ComponentKind = Literal[
    "resistor", "capacitor", "inductor", "diode", "ic", "connector", "other"
]
TextSource = Literal["text", "image", "mixed"]
ConflictKind = Literal["pin_count", "pin_number", "pin_name", "value", "requirement"]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _none_to_list(value: object) -> object:
    """模型常用 null 表示“不知道”；数组字段统一按空数组处理。"""
    return [] if value is None else value


def _none_to_str(value: object) -> object:
    """可选的文本字段允许 null，统一按空字符串处理。"""
    return "" if value is None else value


class Part(_StrictModel):
    lcsc: str
    mfr_pn: str
    manufacturer: str = ""
    topology: Topology
    description: str = ""

    @field_validator("topology", mode="before")
    @classmethod
    def _normalize_topology(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("manufacturer", "description", mode="before")
    @classmethod
    def _allow_null_text(cls, value: object) -> object:
        return _none_to_str(value)


class Vin(_StrictModel):
    min: float
    max: float
    unit: str = "V"


class Vout(_StrictModel):
    settable: bool
    fixed: float | None = None
    vref: float | None = None
    vref_unit: str = "V"
    formula: str | None = None
    unit: str = "V"


class Iout(_StrictModel):
    max: float
    unit: str = "A"


class Fsw(_StrictModel):
    typ: float | None = None
    unit: str = "kHz"
    adjustable: bool = False


class Pin(_StrictModel):
    num: str
    name: str
    type: PinType = "passive"
    function: str

    @field_validator("num", mode="before")
    @classmethod
    def _num_to_str(cls, value: object) -> object:
        # 手册里引脚号常是数字；统一成字符串，比对时不会 1 != "1"。
        return str(value) if isinstance(value, (int, float)) else value

    @field_validator("type", mode="before")
    @classmethod
    def _normalize_type(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value


class AppComponent(_StrictModel):
    ref: str
    kind: ComponentKind
    value: str | None = None
    connects: list[str] = Field(default_factory=list)

    @field_validator("kind", mode="before")
    @classmethod
    def _normalize_kind(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("connects", mode="before")
    @classmethod
    def _connects_null_to_list(cls, value: object) -> object:
        return _none_to_list(value)


class AppCircuit(_StrictModel):
    components: list[AppComponent] = Field(default_factory=list)
    description: str = ""
    notes: list[str] = Field(default_factory=list)

    @field_validator("components", "notes", mode="before")
    @classmethod
    def _allow_null_lists(cls, value: object) -> object:
        return _none_to_list(value)

    @field_validator("description", mode="before")
    @classmethod
    def _allow_null_description(cls, value: object) -> object:
        return _none_to_str(value)


class Tunable(_StrictModel):
    ref: str
    affects: str
    range: list[str] = Field(default_factory=list)
    formula: str | None = None

    @field_validator("range", mode="before")
    @classmethod
    def _range_null_to_list(cls, value: object) -> object:
        return _none_to_list(value)


class Evidence(_StrictModel):
    pages: list[int]
    images_extracted: bool = False
    images_used: bool = False
    text_source: TextSource = "text"
    empty_text_pages: list[int] = Field(default_factory=list)

    @field_validator("text_source", mode="before")
    @classmethod
    def _normalize_text_source(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("empty_text_pages", mode="before")
    @classmethod
    def _empty_pages_null_to_list(cls, value: object) -> object:
        return _none_to_list(value)


class Missing(_StrictModel):
    field: str
    reason: str


class Conflict(_StrictModel):
    kind: ConflictKind
    detail: str


class DatasheetSpec(_StrictModel):
    part: Part
    vin: Vin
    vout: Vout
    iout: Iout
    fsw: Fsw = Field(default_factory=Fsw)
    pins: list[Pin]
    app_circuit: AppCircuit = Field(default_factory=AppCircuit)
    layout_hints: list[str] = Field(default_factory=list)
    tunable: list[Tunable] = Field(default_factory=list)
    protection: list[str] = Field(default_factory=list)
    evidence: Evidence
    missing: list[Missing] = Field(default_factory=list)
    conflicts: list[Conflict] = Field(default_factory=list)

    @field_validator(
        "layout_hints", "tunable", "protection", "missing", "conflicts",
        mode="before",
    )
    @classmethod
    def _allow_null_lists(cls, value: object) -> object:
        return _none_to_list(value)

    @model_validator(mode="after")
    def _pin_numbers_unique(self) -> "DatasheetSpec":
        seen: set[str] = set()
        duplicates: list[str] = []
        for pin in self.pins:
            if pin.num in seen:
                duplicates.append(pin.num)
            seen.add(pin.num)
        if duplicates:
            raise ValueError(f"pins.num 重复：{sorted(set(duplicates))}")
        return self


def _format_location(location: tuple[Any, ...]) -> str:
    return ".".join(str(part) for part in location) or "<root>"


def format_validation_errors(exc: ValidationError) -> list[str]:
    """把 pydantic 的错误压成“字段: 原因”，供 agent 重试提示词使用。"""
    messages: list[str] = []
    for error in exc.errors(include_url=False):
        location = _format_location(tuple(error.get("loc") or ()))
        messages.append(f"{location}: {error.get('msg', 'invalid value')}")
    return messages


def parse_spec(payload: dict[str, Any]) -> DatasheetSpec:
    """解析并做结构校验；结构错误抛 `ValidationError`。"""
    return DatasheetSpec.model_validate(payload)


def validate_spec(
    payload: dict[str, Any],
    *,
    lcsc: str,
    page_count: int,
) -> list[str]:
    """按节点 2 验收表校验，返回全部错误（空列表 = 通过）。

    这里只管“结构 + 必填 + 取值范围”；`conflicts[]` 不在这里修正，
    节点 2 会把它当成硬停条件。
    """
    try:
        spec = parse_spec(payload)
    except ValidationError as exc:
        return format_validation_errors(exc)

    errors: list[str] = []

    if spec.part.lcsc.strip().upper() != lcsc.upper():
        errors.append(
            f"part.lcsc: 必须等于节点 1 的 LCSC（{lcsc}），实际 {spec.part.lcsc!r}"
        )
    if not spec.part.mfr_pn.strip():
        errors.append("part.mfr_pn: 不能为空")
    if not spec.part.topology.strip():
        errors.append("part.topology: 不能为空")

    if spec.vin.min <= 0 or spec.vin.max <= 0:
        errors.append("vin: min/max 必须为正数")
    elif spec.vin.min >= spec.vin.max:
        errors.append(
            f"vin: min（{spec.vin.min}）必须小于 max（{spec.vin.max}）"
        )
    if spec.iout.max <= 0:
        errors.append("iout.max: 必须为正数")

    if spec.vout.settable:
        if spec.vout.vref is None or spec.vout.vref <= 0:
            errors.append("vout.vref: settable=true 时必须给出正数 vref")
        if not (spec.vout.formula or "").strip():
            errors.append("vout.formula: settable=true 时不能为空")
    elif spec.vout.fixed is None or spec.vout.fixed <= 0:
        errors.append("vout.fixed: settable=false 时必须为正数")

    if not spec.pins:
        errors.append("pins: 不能为空")
    for index, pin in enumerate(spec.pins):
        if not pin.name.strip():
            errors.append(f"pins[{index}].name: 不能为空")
        if not pin.function.strip():
            errors.append(f"pins[{index}].function: 不能为空")

    if not spec.app_circuit.components and not spec.app_circuit.description.strip():
        errors.append(
            "app_circuit: components 与 description 至少有一个非空"
        )
    if not spec.evidence.images_extracted and not spec.app_circuit.description.strip():
        errors.append(
            "app_circuit.description: images_extracted=false 时必须给出文字描述"
        )

    if not spec.evidence.pages:
        errors.append("evidence.pages: 不能为空")
    else:
        bad_pages = [
            page
            for page in spec.evidence.pages
            if not (1 <= int(page) <= int(page_count))
        ]
        if bad_pages:
            errors.append(
                f"evidence.pages: 页码必须在 1..{page_count} 内，越界：{bad_pages}"
            )

    return errors
