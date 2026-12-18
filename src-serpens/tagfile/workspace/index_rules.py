"""Workspace-relative search exclusions. These are not file access or sync rules."""

from fnmatch import fnmatchcase
from hashlib import sha256
import json

from .mount import is_utf8_path
from .records import read_json, write_json


SYSTEM_DIRS = ("$RECYCLE.BIN", "System Volume Information", "Windows", "Recovery",
               "$WinREAgent", ".Spotlight-V100", ".Trashes", ".fseventsd", "lost+found")
DEVELOPMENT_DIRS = ("node_modules", ".git", ".venv", ".uv-cache", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache")
_SYSTEM = frozenset(name.casefold() for name in SYSTEM_DIRS)


def _lines(values, *, literal=False):
    if not isinstance(values, list) or len(values) > 256:
        raise ValueError("索引规则数量无效")
    result = {}
    for value in values:
        if not isinstance(value, str) or not is_utf8_path(value) or len(value) > 2048:
            raise ValueError("索引规则无效")
        value = value.replace("\\", "/").removesuffix("/")
        parts = value.split("/")
        if (any(part in ("", ".", "..") for part in parts) or ":" in value
                or any(ord(char) < 32 for char in value) or literal and any(c in value for c in "*?")):
            raise ValueError("请使用工作空间内的相对路径")
        result.setdefault(value.casefold(), value)
    return list(result.values())


def _matches(parts, pattern):
    # A single name applies at any depth. Slash-separated globs start at the
    # workspace root. A matching ancestor excludes its entire subtree.
    if len(pattern) == 1:
        return any(fnmatchcase(part, pattern[0]) for part in parts)
    positions = {0}
    for token in pattern:
        if token == "**":
            positions = range(min(positions), len(parts) + 1)
        else:
            positions = {i + 1 for i in positions if i < len(parts) and fnmatchcase(parts[i], token)}
        if not positions:
            return False
    return True


class IndexRules:
    def __init__(self, data=None):
        if data is None:
            data = {"system": True, "directories": [], "patterns": []}
        if (not isinstance(data, dict) or set(data) - {"development"} != {"system", "directories", "patterns"}
                or type(data.get("development", False)) is not bool
                or not isinstance(data["system"], bool)):
            raise ValueError("索引配置无效")
        directories = _lines(data["directories"], literal=True)
        patterns = _lines(data["patterns"])
        self.data = {"system": data["system"], "directories": directories, "patterns": patterns}
        self.development = frozenset(DEVELOPMENT_DIRS) if data.get("development") else frozenset()
        if self.development:
            self.data["development"] = True
        self.directories = tuple(name.casefold() for name in directories)
        self.patterns = [pattern.casefold().split("/") for pattern in patterns]
        # Preserve existing signatures for users who did not opt in.
        policy = [self.data, SYSTEM_DIRS]
        if self.development:
            policy.append(DEVELOPMENT_DIRS)
        encoded = json.dumps(policy, sort_keys=True).encode()
        self.signature = int.from_bytes(sha256(encoded).digest()[:7], "big")

    @staticmethod
    def _path(store):
        path = store._internal / "index-rules.json"
        if path.is_symlink() or path.is_junction() or (path.exists() and not path.is_file()):
            raise ValueError("索引规则文件无效")
        return path

    @classmethod
    def load(cls, store):
        path = cls._path(store)
        return cls(read_json(path)) if path.exists() else cls()

    def save(self, store):
        write_json(self._path(store), self.data)

    def excludes(self, path):
        if not path:
            return False
        if self.data["system"] and path.partition("/")[0].casefold() in _SYSTEM:
            return True
        if self.development and not self.development.isdisjoint(path.casefold().split("/")):
            return True
        if not self.directories and not self.patterns:
            return False
        folded = path.casefold()
        if any(folded == d or folded.startswith(d + "/") for d in self.directories):
            return True
        if not self.patterns:
            return False
        parts = folded.split("/")
        return any(_matches(parts, pattern) for pattern in self.patterns)
