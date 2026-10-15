"""Shared model/tool contracts and fail-closed local JSON Schema validation."""

import json
import math
from dataclasses import dataclass, field, fields
from typing import Any


AGENT_ROLES = frozenset({"leader", "reasoning", "sql", "analysis", "visualization", "document"})
MAX_ARGUMENT_BYTES = 64 * 1024
MAX_SCHEMA_DEPTH = 16


class ToolValidationError(ValueError):
    """A safe error: never includes input values or model-generated text."""


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    data: Any = None
    artifacts: list = field(default_factory=list)
    error: str | None = None


@dataclass(frozen=True)
class ModelReply:
    content: str | None
    tool_calls: list[ToolCall]
    usage: dict
    model: str
    raw_message: dict


def _from_dict(cls, value):
    if not isinstance(value, dict) or set(value) != {item.name for item in fields(cls)}:
        raise ValueError("计划或审查字段无效。")
    return cls(**value)


@dataclass(frozen=True)
class StepProposal:
    title: str
    member: str
    tool_name: str
    arguments: dict
    expected_result: str
    rationale_summary: str
    next_action: str

    def __post_init__(self):
        if (any(not isinstance(value, str) for value in (
                self.title, self.member, self.tool_name, self.expected_result, self.rationale_summary))
                or self.member not in AGENT_ROLES or not isinstance(self.arguments, dict)
                or not isinstance(self.next_action, str)
                or self.next_action not in {"continue", "final_answer", "ask_user"}):
            raise ValueError("计划字段或下一步动作无效。")

    @classmethod
    def from_dict(cls, value: dict) -> "StepProposal":
        return _from_dict(cls, value)


@dataclass(frozen=True)
class StepReview:
    accepted: bool
    confidence: float
    feedback: str

    def __post_init__(self):
        if (not isinstance(self.accepted, bool) or isinstance(self.confidence, bool)
                or not isinstance(self.confidence, (int, float))
                or not 0 <= self.confidence <= 1 or not math.isfinite(self.confidence)
                or not isinstance(self.feedback, str)):
            raise ValueError("审查必须提供布尔结论与 0～1 的有限评分。")

    @property
    def approved(self) -> bool:
        """Model review only; callers must ALSO enforce permissions and parameters."""
        return self.accepted and self.confidence >= 0.8

    @classmethod
    def from_dict(cls, value: dict) -> "StepReview":
        return _from_dict(cls, value)


_TYPES = {"object", "array", "string", "integer", "number", "boolean", "null"}
_KEYWORDS = {"type", "properties", "required", "additionalProperties", "items", "enum", "const",
             "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "minLength", "maxLength",
             "minItems", "maxItems", "anyOf", "oneOf", "title", "description", "default", "examples"}


def _finite_number(value):
    return (not isinstance(value, bool) and
            (isinstance(value, int) or isinstance(value, float) and math.isfinite(value)))


def _plain_json(value, depth=0):
    if depth > MAX_SCHEMA_DEPTH:
        raise ToolValidationError("工具参数或 schema 嵌套过深。")
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ToolValidationError("JSON 对象字段必须是文本。")
            _plain_json(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _plain_json(item, depth + 1)
    elif value is not None and not isinstance(value, (str, bool)) and not _finite_number(value):
        raise ToolValidationError("工具参数或 schema 必须是有限 JSON 数据。")


def _json_size(value, limit=MAX_ARGUMENT_BYTES):
    _plain_json(value)
    try:
        serialized = json.dumps(value, ensure_ascii=False, allow_nan=False)
        if len(serialized.encode("utf-8")) > limit:
            raise ToolValidationError("工具参数或 schema 超出大小限制。")
    except (TypeError, ValueError, RecursionError, UnicodeError):
        raise ToolValidationError("工具参数或 schema 必须是有限 JSON 数据。") from None


def _schema(schema, depth):
    if depth > MAX_SCHEMA_DEPTH or not isinstance(schema, dict) or set(schema) - _KEYWORDS:
        raise ToolValidationError("工具 schema 无效或使用了不支持的约束。")
    types = schema.get("type", [])
    types = [types] if isinstance(types, str) else types
    if (not isinstance(types, list) or any(not isinstance(t, str) or t not in _TYPES for t in types)
            or ("type" in schema and not types) or len(types) != len(set(types))):
        raise ToolValidationError("工具 schema 类型无效。")
    for keyword in ("title", "description"):
        if keyword in schema and not isinstance(schema[keyword], str):
            raise ToolValidationError("工具 schema 描述无效。")
    if "properties" in schema:
        if not isinstance(schema["properties"], dict):
            raise ToolValidationError("工具 schema 属性无效。")
        for name, child in schema["properties"].items():
            if not isinstance(name, str):
                raise ToolValidationError("工具 schema 属性无效。")
            _schema(child, depth + 1)
    if "required" in schema:
        required = schema["required"]
        if (not isinstance(required, list) or any(not isinstance(name, str) for name in required)
                or len(required) != len(set(required)) or set(required) - set(schema.get("properties", {}))):
            raise ToolValidationError("工具 schema 必填字段无效。")
    if "additionalProperties" in schema:
        additional = schema["additionalProperties"]
        if isinstance(additional, dict):
            _schema(additional, depth + 1)
        elif not isinstance(additional, bool):
            raise ToolValidationError("工具 schema 额外字段约束无效。")
    if "items" in schema:
        _schema(schema["items"], depth + 1)
    for keyword in ("anyOf", "oneOf"):
        if keyword in schema:
            variants = schema[keyword]
            if not isinstance(variants, list) or not variants:
                raise ToolValidationError("工具 schema 候选约束无效。")
            for child in variants:
                _schema(child, depth + 1)
    if "enum" in schema and (not isinstance(schema["enum"], list) or not schema["enum"]):
        raise ToolValidationError("工具 schema 枚举无效。")
    for keyword in ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"):
        if keyword in schema:
            bound = schema[keyword]
            if not _finite_number(bound):
                raise ToolValidationError("工具 schema 数值边界无效。")
    for keyword in ("minLength", "maxLength", "minItems", "maxItems"):
        if keyword in schema:
            bound = schema[keyword]
            if isinstance(bound, bool) or not isinstance(bound, int) or bound < 0:
                raise ToolValidationError("工具 schema 长度边界无效。")


def validate_schema(schema: dict) -> None:
    """Validate the supported subset, rejecting unknown keywords instead of ignoring them."""
    _json_size(schema)
    _schema(schema, 0)


def _matches_type(value, kind):
    return {
        "object": lambda: isinstance(value, dict), "array": lambda: isinstance(value, list),
        "string": lambda: isinstance(value, str), "boolean": lambda: isinstance(value, bool),
        "null": lambda: value is None,
        "number": lambda: _finite_number(value),
        "integer": lambda: _finite_number(value) and int(value) == value,
    }[kind]()


def _same_json(left, right):
    # JSON booleans are not interchangeable with numeric 0/1 in enums/const.
    if isinstance(left, bool) != isinstance(right, bool):
        return False
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_same_json(left[k], right[k]) for k in left)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(_same_json(a, b) for a, b in zip(left, right))
    return left == right


def _value(schema, value, depth):
    if depth > MAX_SCHEMA_DEPTH:
        raise ToolValidationError("工具参数嵌套过深。")
    for keyword in ("anyOf", "oneOf"):
        if keyword in schema:
            matches = 0
            for variant in schema[keyword]:
                try:
                    _value(variant, value, depth + 1)
                    matches += 1
                except ToolValidationError:
                    pass
            if matches == 0 or (keyword == "oneOf" and matches != 1):
                raise ToolValidationError("工具参数不符合候选约束。")
    types = schema.get("type", [])
    types = [types] if isinstance(types, str) else types
    if types and not any(_matches_type(value, kind) for kind in types):
        raise ToolValidationError("工具参数类型不符合 schema。")
    if "enum" in schema and not any(_same_json(value, item) for item in schema["enum"]):
        raise ToolValidationError("工具参数不在允许的枚举范围内。")
    if "const" in schema and not _same_json(value, schema["const"]):
        raise ToolValidationError("工具参数不符合固定值约束。")
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value) or set(schema.get("required", [])) - set(value):
            raise ToolValidationError("工具参数缺少必填字段。")
        properties = schema.get("properties", {})
        additional = schema.get("additionalProperties", True)
        for key, item in value.items():
            if key in properties:
                _value(properties[key], item, depth + 1)
            elif additional is False:
                raise ToolValidationError("工具参数包含未允许的字段。")
            elif isinstance(additional, dict):
                _value(additional, item, depth + 1)
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get("maxItems", MAX_ARGUMENT_BYTES):
            raise ToolValidationError("工具参数数组长度不符合 schema。")
        for item in value:
            _value(schema.get("items", {}), item, depth + 1)
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0) or len(value) > schema.get("maxLength", MAX_ARGUMENT_BYTES):
            raise ToolValidationError("工具参数文本长度不符合 schema。")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        for keyword, invalid in (("minimum", lambda bound: value < bound),
                                 ("maximum", lambda bound: value > bound),
                                 ("exclusiveMinimum", lambda bound: value <= bound),
                                 ("exclusiveMaximum", lambda bound: value >= bound)):
            if keyword in schema and invalid(schema[keyword]):
                raise ToolValidationError("工具参数数值不符合 schema。")


def validate_arguments(schema: dict, arguments: dict) -> None:
    """Check JSON, required fields, types and constraints before any handler runs."""
    validate_schema(schema)
    if not isinstance(arguments, dict):
        raise ToolValidationError("工具参数必须是 JSON 对象。")
    _json_size(arguments)
    _value(schema, arguments, 0)


def _unique_object(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ToolValidationError("工具参数包含重复 JSON 字段。")
        result[name] = value
    return result


def _invalid_constant(_):
    raise ToolValidationError("工具参数必须是有限 JSON。")


def parse_tool_arguments(arguments: str, schema: dict) -> dict:
    """Decode strictly: duplicate keys, NaN/Infinity and non-object arguments fail closed."""
    if not isinstance(arguments, str):
        raise ToolValidationError("工具参数必须是 JSON 文本。")
    try:
        if len(arguments.encode("utf-8")) > MAX_ARGUMENT_BYTES:
            raise ToolValidationError("工具参数超出大小限制。")
        result = json.loads(arguments, object_pairs_hook=_unique_object,
                            parse_constant=_invalid_constant)
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise ToolValidationError("工具参数不是有效的 JSON 对象。") from None
    validate_arguments(schema, result)
    return result
