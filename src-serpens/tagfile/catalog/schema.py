from datetime import date
from math import isfinite
from pathlib import PurePosixPath
from uuid import uuid4

from ..workspace.records import read_json, write_json


class Catalog:
    def __init__(self, root):
        self.path = root / "schema" / "catalog.json"

    def read(self):
        if self.path.exists():
            return read_json(self.path)
        return {"mode": "native", "prefix": "", "delimiter": " ", "groups": [], "fields": []}

    def _save(self, data):
        write_json(self.path, data)
        return data

    def configure(self, mode, delimiter, prefix, directory=""):
        from .compat import tagged_name
        if mode not in {"native", "sidecar", "filename"} or not delimiter or len(delimiter) != 1:
            raise ValueError("标签存储设置无效")
        tagged_name("sample", ["check"], delimiter=delimiter, prefix=prefix)
        values = {"mode": mode, "delimiter": delimiter, "prefix": prefix}
        data = self.read()
        if directory:
            data.setdefault("locations", {})[directory] = values
        else:
            data.update(values)
        return self._save(data)

    def format_for(self, relative):
        data = self.read()
        folders = PurePosixPath(relative)
        for parent in (folders, *folders.parents):
            if str(parent) in data.get("locations", {}):
                return data["locations"][str(parent)]
        return data

    def collection(self, maximum):
        data = self.read()
        data["collectMax"] = min(1000, max(0, int(maximum)))
        return self._save(data)

    def collect(self, tags):
        data = self.read()
        maximum = data.get("collectMax", 0)
        if not maximum:
            return
        titles = {tag["title"].casefold() for group in data["groups"] for tag in group["children"]}
        novel = [tag for tag in tags if tag.casefold() not in titles]
        if not novel:
            return
        collected = next((group for group in data["groups"] if group.get("collected")), None)
        if collected is None:
            collected = {"uuid": str(uuid4()), "title": "已收集标签", "collected": True, "children": []}
            data["groups"].append(collected)
        available = max(0, maximum - len(collected["children"]))
        collected["children"].extend({"title": tag} for tag in novel[:available])
        self._save(data)

    def groups(self, groups):
        if not isinstance(groups, list) or any(not isinstance(g, dict) or not g.get("title") for g in groups):
            raise ValueError("标签组格式无效")
        for group in groups:
            tags = group.setdefault("children", [])
            if any(not isinstance(t, dict) or not isinstance(t.get("title"), str) for t in tags):
                raise ValueError("标签格式无效")
            group.setdefault("uuid", str(uuid4()))
        return self._save({**self.read(), "groups": groups})

    def define_field(self, definition):
        fields = self.read()
        name = definition["name"].strip()
        kind = definition["type"]
        if not name or kind not in {"text", "number", "bool", "date", "enum", "multi"}:
            raise ValueError("无效的字段名称或类型")
        old = next((item for item in fields["fields"] if item["id"] == definition.get("id") or item["name"] == name), None)
        if any(item["name"] == name and item is not old for item in fields["fields"]):
            raise ValueError("字段名称已被使用")
        options = definition.get("options", [])
        if not isinstance(options, list) or any(not isinstance(value, str) or not value for value in options):
            raise ValueError("字段选项无效")
        value = {"id": old["id"] if old else str(uuid4()), "name": name, "type": kind,
                 "options": list(dict.fromkeys(options)), "archived": bool(definition.get("archived"))}
        if old:
            value["aliases"] = list(dict.fromkeys([*old.get("aliases", []), old["name"]]))
        fields["fields"] = [item for item in fields["fields"] if item is not old] + [value]
        self._save(fields)
        return value

    def validate_field(self, name, value):
        definition = next((row for row in self.read()["fields"] if row["name"] == name or row["id"] == name), None)
        if definition is None:
            if not isinstance(value, str) or len(value) > 4096:
                raise ValueError("未定义字段仅接受文本")
            return name
        if definition["archived"]:
            raise ValueError("字段已归档")
        kind, options = definition["type"], definition["options"]
        valid = {
            "text": lambda: isinstance(value, str) and len(value) <= 4096,
            "number": lambda: type(value) in {float, int} and isfinite(value),
            "bool": lambda: type(value) is bool,
            "date": lambda: isinstance(value, str) and date.fromisoformat(value) is not None,
            "enum": lambda: isinstance(value, str) and value in options,
            "multi": lambda: isinstance(value, list) and all(isinstance(item, str) and item in options for item in value),
        }
        if not valid[kind]():
            raise ValueError("字段值不符合类型或选项")
        return definition["name"]

    def display_fields(self, values):
        result = values.copy()
        for definition in self.read()["fields"]:
            name = definition["name"]
            for alias in definition.get("aliases", []):
                if alias != name and alias in result:
                    result.setdefault(name, result.pop(alias))
        return result
