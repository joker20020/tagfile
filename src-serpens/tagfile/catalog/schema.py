from hashlib import sha256
from json import dumps
from pathlib import PurePosixPath
from uuid import UUID, uuid4, uuid5

from ..workspace.records import read_json, write_json
from .field_values import FIELD_TYPES, OPTION_TYPES, convert_field_value, valid_field_value


def _field_owners(fields):
    owners = {field["name"]: field for field in fields}
    for field in fields:
        owners.setdefault(field["id"], field)
    for field in fields:
        for alias in field.get("aliases", []):
            owners.setdefault(alias, field)
    return owners


DEFAULT_COLLECTION_LIMIT = 1000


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

    def format_for(self, relative, *, data=None):
        if data is None:
            data = self.read()
        if not data.get("locations"):
            return data
        folders = PurePosixPath(relative)
        for parent in (folders, *folders.parents):
            if str(parent) in data.get("locations", {}):
                return data["locations"][str(parent)]
        return data

    def collection(self, maximum, *, metadata=None):
        data = self.read()
        if metadata is not None:
            self.include_existing(data, metadata)
        data["collectMax"] = min(1000, max(0, int(maximum)))
        return self._save(data)

    def tag_preferences(self, color, text_color, drag_order):
        from re import fullmatch

        if (not isinstance(color, str) or not isinstance(text_color, str)
                or not fullmatch(r"#[\da-fA-F]{6}", color) or not fullmatch(r"#[\da-fA-F]{6}", text_color)
                or type(drag_order) is not bool):
            raise ValueError("标签库显示偏好无效")
        return self._save({**self.read(), "defaultColor": color,
                           "defaultTextColor": text_color, "dragOrder": drag_order})

    @staticmethod
    def include_tags(data, tags):
        maximum = data.get("collectMax", DEFAULT_COLLECTION_LIMIT)
        if not maximum:
            return False
        titles = {tag["title"].casefold() for group in data["groups"] for tag in group["children"]}
        collected = next((group for group in data["groups"] if group.get("collected")), None)
        available = maximum - (len(collected["children"]) if collected else 0)
        if available <= 0:
            return False
        novel = []
        for tag in tags:
            if tag.casefold() not in titles:
                titles.add(tag.casefold())
                novel.append({"title": tag})
                if len(novel) == available:
                    break
        if not novel:
            return False
        if collected is None:
            collected = {"uuid": str(uuid4()), "title": "已收集标签", "collected": True, "children": []}
            data["groups"].append(collected)
        collected["children"].extend(novel)
        return True

    @staticmethod
    def include_existing(data, metadata):
        if "collectMax" not in data:
            data["collectMax"] = DEFAULT_COLLECTION_LIMIT
            Catalog.include_tags(data, (tag for row in metadata.values() if not row.get("deleted")
                                        for tag in row["tags"]))

    def collect(self, tags, *, metadata=None):
        data = self.read()
        changed = self.include_tags(data, tags)
        if metadata is not None and "collectMax" not in data:
            self.include_existing(data, metadata)
            changed = True
        if changed:
            self._save(data)

    def groups(self, groups):
        if not isinstance(groups, list) or any(not isinstance(g, dict) or not g.get("title") for g in groups):
            raise ValueError("标签组格式无效")
        for group in groups:
            tags = group.setdefault("children", [])
            if any(not isinstance(t, dict) or not isinstance(t.get("title"), str) for t in tags):
                raise ValueError("标签格式无效")
            group.setdefault("uuid", str(uuid4()))
        data = self.read()
        data.setdefault("collectMax", DEFAULT_COLLECTION_LIMIT)
        return self._save({**data, "groups": groups})

    def define_field(self, definition):
        data = self.read()
        old, value = self._field_definition(data, definition)
        if old and (old["type"] != value["type"] or (
            old["type"] in OPTION_TYPES and not set(old["options"]).issubset(value["options"])
        )):
            raise ValueError("字段类型或可用选项已变更，请先预览并确认")
        return self._save_field(data, old, value)

    def _field_definition(self, data, definition):
        name = definition.get("name")
        kind = definition.get("type")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 128:
            raise ValueError("无效的字段名称或类型")
        if not isinstance(kind, str) or kind not in FIELD_TYPES:
            raise ValueError("无效的字段名称或类型")
        name = name.strip()
        identity = definition.get("id")
        if identity is not None:
            old = next((item for item in data["fields"] if item["id"] == identity), None)
            if old is None:
                raise ValueError("字段已不存在，请刷新后重试")
        else:
            old = next((item for item in data["fields"] if item["name"] == name), None)
        owner = _field_owners(data["fields"]).get(name)
        if owner is not None and owner is not old:
            raise ValueError("字段名称已被使用或保留为其他字段的旧名")
        options = definition.get("options", [])
        if not isinstance(options, list) or any(not isinstance(value, str) or not value for value in options):
            raise ValueError("字段选项无效")
        value = {"id": old["id"] if old else str(uuid4()), "name": name, "type": kind,
                 "options": list(dict.fromkeys(options)), "archived": bool(definition.get("archived"))}
        if old:
            aliases = dict.fromkeys([*old.get("aliases", []), old["name"]])
            aliases.pop(name, None)
            if aliases:
                value["aliases"] = list(aliases)
        return old, value

    def _save_field(self, data, old, value):
        if old == value:
            return value
        if old:
            data["fields"] = [value if item is old else item for item in data["fields"]]
        else:
            data["fields"].append(value)
        self._save(data)
        return value

    def _field_change(self, store, data, definition):
        old, value = self._field_definition(data, definition)
        if old is None:
            raise ValueError("请选择现有字段进行预览")
        owners = _field_owners(data["fields"])
        keys = dict.fromkeys([old["name"], old["id"], *old.get("aliases", []), value["name"]])
        keys = [key for key in keys if owners.get(key, old) is old]
        entries, conversions, revisions = [], [], []
        counts = {"converted": 0, "unchanged": 0, "failed": 0}
        metadata = store._metadata(store._internal)
        for entry in sorted(metadata.values(), key=lambda row: (row["path"].casefold(), row["path"], row["id"])):
            if entry.get("deleted"):
                continue
            fields = entry.get("fields", {})
            originals = {key: fields[key] for key in keys if key in fields}
            if not originals:
                continue
            key, original = next(iter(originals.items()))
            row = {"entryId": entry["id"], "path": entry["path"], "oldValue": original}
            revisions.append((entry["id"], entry["revision"], originals))
            if len(originals) > 1:
                row.update(status="failed", reason="同一条目存在多个名称下的旧值", oldValue=originals)
            else:
                try:
                    converted = convert_field_value(value, original)
                except ValueError as error:
                    row.update(status="failed", reason=str(error))
                else:
                    status = "unchanged" if converted is original else "converted"
                    row.update(status=status, newValue=converted)
                    if status == "converted":
                        conversions.append((entry, key, converted))
            counts[row["status"]] += 1
            entries.append(row)
        snapshot = [store.workspace_id, str(store.root), old, value, entries, revisions]
        token = sha256(dumps(snapshot, ensure_ascii=True, sort_keys=True).encode("ascii")).hexdigest()
        preview = {"token": token, "oldType": old["type"], "newType": value["type"],
                   "total": len(entries), **counts, "entries": entries}
        return old, value, preview, conversions

    def preview_field_change(self, store, definition):
        with store._lock:
            if self.path != store.catalog.path:
                raise ValueError("工作空间已改变，请重新预览")
            _, _, preview, _ = self._field_change(store, self.read(), definition)
            return preview

    def confirm_field_change(self, store, definition, token):
        with store._lock:
            if self.path != store.catalog.path:
                raise ValueError("工作空间已改变，请重新预览")
            data = self.read()
            old, value, preview, conversions = self._field_change(store, data, definition)
            if token != preview["token"]:
                raise ValueError("字段或条目已变更，请重新预览后确认")
            # Publish the definition only after the entry history has been written. A fresh
            # preview after interruption classifies any already converted entries as unchanged.
            for entry, key, converted in conversions:
                operation = str(uuid5(UUID(store.workspace_id), f"field-change:{store.actor}:{token}:{entry['id']}"))
                store.record({**entry, "fields": {**entry["fields"], key: converted}},
                             {"fieldMigration": value["id"]}, operation, entry)
            return self._save_field(data, old, value)

    def validate_field(self, name, value):
        definition = _field_owners(self.read()["fields"]).get(name)
        if definition is None:
            if not isinstance(value, str) or len(value) > 4096:
                raise ValueError("未定义字段仅接受文本")
            return name
        if definition["archived"]:
            raise ValueError("字段已归档")
        if not valid_field_value(definition, value):
            raise ValueError("字段值不符合类型或选项")
        return definition["name"]

    def display_fields(self, values, *, data=None):
        result = values.copy()
        if not result:
            return result
        definitions = (self.read() if data is None else data)["fields"]
        owners = _field_owners(definitions)
        for definition in definitions:
            name = definition["name"]
            for alias in [*definition.get("aliases", []), definition["id"]]:
                if name not in result and alias in result and owners.get(alias) is definition:
                    result[name] = result.pop(alias)
        return result
