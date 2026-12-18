"""Declarative cleanup rules. Paths are resolved only by the guarded workspace walker."""

from copy import deepcopy
from functools import cache
import os
from pathlib import Path
import re
import sys
import tempfile

import yaml

from .cleanup_presets import PRESETS
from .mount import is_utf8_path


CATEGORIES = ("system", "browser", "dev", "ai", "apps", "gpu")
PLATFORMS = ("windows", "macos", "linux")
VARIABLES = {"WORKSPACE", "HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "TEMP", "TMPDIR", "WINDIR", "PROGRAMDATA"}
FIELDS = {"id", "name", "category", "risk", "os", "default_selected", "delete", "action", "description",
          "targets", "days", "minMiB", "recursive", "services"}


class RuleLoader(yaml.SafeLoader):
    """No object construction, aliases, merge keys or silent duplicate keys."""
    depth = 0

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent) or self.depth >= 12:
            raise ValueError("YAML aliases and deep nesting are not supported")
        self.depth += 1
        try:
            return super().compose_node(parent, index)
        finally:
            self.depth -= 1

    def construct_mapping(self, node, deep=False):
        fields = {}
        for key, value in node.value:
            name = self.construct_object(key, deep=True)
            if not isinstance(name, str) or name in fields:
                raise ValueError(f"Invalid or repeated YAML key: {name!r}")
            fields[name] = self.construct_object(value, deep=True)
        return fields


def _text(value, maximum):
    if (not isinstance(value, str) or not value.strip() or len(value) > maximum
            or not is_utf8_path(value) or any(ord(c) < 32 and c not in "\n\r\t" for c in value)):
        raise ValueError("Invalid or missing text")
    return value.strip()


def _platforms(values):
    if not isinstance(values, list) or any(value not in PLATFORMS for value in values):
        raise ValueError("os must be a list of windows, macos or linux")
    return values


def current_os():
    return "windows" if sys.platform == "win32" else "macos" if sys.platform == "darwin" else "linux"


def applies(data):
    return not data.get("os") or current_os() in data["os"]


def _globs(values, *, paths=False):
    if not isinstance(values, list) or len(values) > 32 or paths and not values:
        raise ValueError("Expected a list of up to 32 patterns")
    result = []
    for value in values:
        value = _text(value, 1024).replace("\\", "/").removesuffix("/")
        parts = value.split("/")
        if (any(part in {"", ".", ".."} or part.endswith((" ", ".")) or len(part) > 255 for part in parts)
                or ":" in value or any(ord(c) < 32 for c in value) or len(parts) > 48):
            raise ValueError(f"Invalid relative path or pattern: {value}")
        if "${" in value:
            if not paths or parts[0] not in {"${" + key + "}" for key in VARIABLES} or "${" in "/".join(parts[1:]):
                raise ValueError(f"Unknown or misplaced variable: {value}")
            if parts[0] not in {"${TEMP}", "${TMPDIR}", "${WORKSPACE}"} and len(parts) == 1:
                raise ValueError(f"Specify a subdirectory of {value}")
        if paths and "**" in parts:
            raise ValueError("Use ** in include/exclude, not in target paths")
        result.append(value)
    return result


def _normalize(raw, *, stored=False):
    if not isinstance(raw, dict):
        raise ValueError("A rule must be a mapping")
    allowed = FIELDS | ({"enabled", "permanent", "report"} if stored else set())
    unknown = set(raw) - allowed
    if unknown:
        raise ValueError(f"Unknown field: {next(iter(unknown))}")
    key = _text(raw.get("id"), 96)
    if not re.fullmatch(r"[a-zA-Z0-9_-]+(?:\.[a-zA-Z0-9_-]+)+", key):
        raise ValueError("Expected an ID such as custom.old_logs")
    if raw.get("category") not in CATEGORIES or raw.get("risk") not in ("L0", "L1", "L2"):
        raise ValueError("Invalid category or risk")
    if raw.get("action", "") not in ("", "report") or raw.get("delete", "recycle") not in ("recycle", "permanent"):
        raise ValueError("Unsupported action or delete mode")
    if "services" in raw and (raw["risk"] != "L2" or not isinstance(raw["services"], list)):
        raise ValueError("Service rules require risk L2 and a service list")
    for field in ("default_selected", "enabled", "permanent", "recursive", "report"):
        if field in raw and type(raw[field]) is not bool:
            raise ValueError(f"{field} must be true or false")
    report = raw["risk"] != "L1" or raw.get("action") == "report" or raw.get("report", False)
    days = raw.get("days", 0 if report else 7)
    size = raw.get("minMiB", 0)
    if (type(days) is not int or not (0 if report else 1) <= days <= 36500
            or type(size) is not int or not 0 <= size <= 10_000_000):
        raise ValueError("Invalid days or minMiB")
    if not isinstance(raw.get("targets"), list) or not 1 <= len(raw["targets"]) <= 16:
        raise ValueError("Provide 1 to 16 targets")
    targets = []
    for entry in raw["targets"]:
        if not isinstance(entry, dict) or set(entry) - {"paths", "os", "include", "exclude"}:
            raise ValueError("Invalid target")
        targets.append({"os": _platforms(entry.get("os", [])), "paths": _globs(entry.get("paths"), paths=True),
                        "include": _globs(entry.get("include", [])), "exclude": _globs(entry.get("exclude", []))})
    if sum(len(t["paths"]) for t in targets) > 64:
        raise ValueError("Too many target paths")
    return {"id": key, "name": _text(raw.get("name"), 80), "description": _text(raw["description"], 800)
            if raw.get("description") else "", "category": raw["category"], "risk": raw["risk"],
            "os": _platforms(raw.get("os", [])), "targets": targets, "report": report,
            "enabled": raw.get("enabled", raw.get("default_selected", True)), "recursive": raw.get("recursive", True),
            "permanent": not report and raw.get("permanent", False), "days": days, "minMiB": size}


def parse(text, *, internal=False):
    if not isinstance(text, str) or not is_utf8_path(text) or len(text.encode("utf-8")) > 131072:
        raise ValueError("YAML is invalid or exceeds 128 KiB")
    try:
        data = yaml.load(text, Loader=RuleLoader)
    except (yaml.YAMLError, OverflowError, RecursionError) as exc:
        raise ValueError(str(exc)[:400]) from exc
    if not isinstance(data, list) or not 1 <= len(data) <= 32:
        raise ValueError("Use a YAML list with 1 to 32 rules")
    rules = []
    ids = set() if internal else set(builtins())
    for position, raw in enumerate(data, 1):
        try:
            rule = _normalize(raw)
            if rule["id"] in ids:
                raise ValueError(f"Duplicate or reserved ID: {rule['id']}")
            ids.add(rule["id"])
            rules.append(rule)
        except ValueError as exc:
            raise ValueError(f"#{position} · {exc}") from exc
    return rules


@cache
def builtins():
    return {rule["id"]: rule for rule in parse(PRESETS, internal=True)}


def validate_stored(data):
    rule = _normalize(data, stored=True)
    original = builtins().get(rule["id"])
    if original and any(rule[field] != original[field] for field in ("targets", "os", "risk", "report", "category")):
        raise ValueError("Cannot override a built-in rule")
    return rule


def export(rules):
    document = []
    for raw in rules:
        rule = deepcopy(validate_stored(raw))
        rule["default_selected"] = rule.pop("enabled")
        rule["delete"] = "permanent" if rule.pop("permanent") else "recycle"
        if rule.pop("report"):
            rule["action"] = "report"
        document.append(rule)
    return yaml.safe_dump(document, allow_unicode=True, sort_keys=False)


def variables(root):
    home = Path.home()
    temp = Path(tempfile.gettempdir())
    result = {"WORKSPACE": root, "HOME": home, "USERPROFILE": home, "TEMP": temp, "TMPDIR": temp,
              "LOCALAPPDATA": home, "APPDATA": home / ("Library/Application Support" if sys.platform == "darwin" else ".config")}
    if sys.platform == "win32":
        for key in ("LOCALAPPDATA", "APPDATA", "WINDIR", "PROGRAMDATA"):
            if os.environ.get(key):
                result[key] = Path(os.environ[key])
            else:
                result.pop(key, None)
    return result


def components(root, pattern):
    """Resolve allowlisted variables lexically, keeping variable content literal."""
    parts = pattern.split("/")
    base = root
    if parts[0].startswith("${"):
        base = variables(root).get(parts.pop(0)[2:-1])
    if not base or not base.is_absolute() or ".." in base.parts:
        return None
    # If the workspace is itself the cache folder, match the exact target root.
    while not base.is_relative_to(root) and parts and not any(c in parts[0] for c in "*?["):
        base /= parts.pop(0)
    if not base.is_relative_to(root):
        return None
    return base.relative_to(root).parts, parts
