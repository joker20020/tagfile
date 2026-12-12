from datetime import date
from decimal import Decimal, InvalidOperation
from math import isfinite
import re


FIELD_TYPES = {"text", "number", "bool", "date", "enum", "multi"}
OPTION_TYPES = {"enum", "multi"}
DECIMAL_TEXT = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
MAX_EXACT_INTEGER = 2**53 - 1
BOOLEAN_TEXT = {"true": True, "false": False, "1": True, "0": False, "是": True, "否": False}


def valid_field_value(definition, value):
    kind, options = definition["type"], definition["options"]
    if kind == "text":
        return isinstance(value, str) and len(value) <= 4096
    if kind == "number":
        return type(value) is int or (type(value) is float and isfinite(value))
    if kind == "bool":
        return type(value) is bool
    if kind == "date":
        if not isinstance(value, str):
            return False
        try:
            date.fromisoformat(value)
        except ValueError:
            return False
        return True
    if kind == "enum":
        return isinstance(value, str) and value in options
    return isinstance(value, list) and all(isinstance(item, str) and item in options for item in value)


def _number(text):
    if not DECIMAL_TEXT.fullmatch(text):
        raise ValueError("不是明确的数字")
    try:
        number = Decimal(text)
        if number == number.to_integral_value():
            if number.copy_abs() <= MAX_EXACT_INTEGER:
                return int(number)
        else:
            candidate = float(number)
            if isfinite(candidate) and Decimal(str(candidate)) == number:
                return candidate
    except (InvalidOperation, OverflowError):
        pass
    raise ValueError("转换会超出数字精度或范围")


def convert_field_value(definition, value):
    """Convert values only when their content has an unambiguous representation."""
    kind = definition["type"]
    if valid_field_value(definition, value):
        return value
    if kind == "number" and isinstance(value, str):
        return _number(value.strip())
    if kind == "bool" and isinstance(value, str):
        text = value.strip().casefold()
        if text in BOOLEAN_TEXT:
            return BOOLEAN_TEXT[text]
    if kind == "date" and isinstance(value, str):
        try:
            return date.fromisoformat(value.strip()).isoformat()
        except ValueError:
            raise ValueError("需要有效的 ISO 日期") from None
    if kind == "multi" and isinstance(value, str) and value in definition["options"]:
        return [value]
    if kind in {"enum", "text"} and isinstance(value, list) and len(value) == 1:
        if valid_field_value(definition, value[0]):
            return value[0]
    if kind == "text" and type(value) in {int, float, bool}:
        candidate = str(value).lower()
        if valid_field_value(definition, candidate):
            return candidate
    if kind in OPTION_TYPES:
        raise ValueError("现有值无法完整匹配新选项")
    raise ValueError("现有值无法转换为目标类型")
