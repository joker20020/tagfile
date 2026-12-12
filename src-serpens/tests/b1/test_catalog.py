from datetime import datetime
from uuid import uuid4

import pytest

from tagfile.catalog.compat import Sidecar, filename_tags, tagged_name
from tagfile.catalog.tags import smart_tag
from tagfile.catalog.search import matches
from tagfile.workspace.records import write_json
from tagfile.workspace.registry import WorkspaceRegistry


def test_sidecar_keeps_unknown_properties(tmp_path):
    photo = tmp_path / "山景.jpg"
    photo.write_bytes(b"photo")
    sidecar = Sidecar(photo)
    write_json(sidecar.path, {"description": "first trip", "tags": [{"title": "travel", "color": "#123456"}]})
    sidecar.write(["travel", "mountain"])
    assert sidecar.read()["description"] == "first trip"
    assert sidecar.read()["tags"][0]["color"] == "#123456"
    assert sidecar.tags() == ["travel", "mountain"]


def test_filename_tags_support_custom_separator_and_keep_extension():
    name = tagged_name("sample.raw.jpg", ["mountain", "travel"], delimiter="_", prefix="~")
    assert name == "sample.raw~[mountain_travel].jpg"
    assert filename_tags(name, delimiter="_", prefix="~") == ("sample.raw.jpg", ["mountain", "travel"])


def test_filename_and_sidecar_tags_appear_in_workspace_search(tmp_path):
    root = tmp_path / "photos"
    root.mkdir()
    photo = root / "山景[旅行].jpg"
    photo.touch()
    Sidecar(photo).write(["风景"])
    registry = WorkspaceRegistry(tmp_path / "device")
    workspace = registry.open(root)
    store = registry.store(workspace.id)
    [entry] = store.list_entries("", 0, 10, "+旅行 +风景 -草稿")["entries"]
    assert set(entry["tags"]) == {"旅行", "风景"}


def test_combinations_include_date_ranges_and_field_filters():
    entry = {"path": "photos/one.jpg", "tags": ["travel", "mountain", "20260101-20261231"],
             "fields": {"rating": 5}}
    assert matches(entry, "+travel |mountain |beach -draft rating:5 date:20261212")
    assert not matches(entry, "+travel -mountain")
    assert smart_tag("tomorrow", datetime(2026, 12, 31, 23, 50)) == "20270101"


def test_typed_field_rejects_mismatched_values_and_undo_checks_revision(tmp_path):
    root = tmp_path / "files"
    root.mkdir()
    (root / "photo.jpg").touch()
    registry = WorkspaceRegistry(tmp_path / "device")
    store = registry.store(registry.open(root).id)
    store.catalog.define_field({"name": "rating", "type": "number"})
    [entry] = store.list_entries("", 0, 10)["entries"]
    with pytest.raises(ValueError):
        store.field(entry["id"], "rating", "five", str(uuid4()), 0)
    operation_id = str(uuid4())
    store.field(entry["id"], "rating", 5, operation_id, 0)
    assert store.undo(entry["id"], operation_id, str(uuid4()), 1)["fields"] == {}


def test_ai_can_undo_its_value_without_removing_an_unrelated_manual_tag(tmp_path):
    root = tmp_path / "files"
    root.mkdir()
    (root / "photo.jpg").touch()
    registry = WorkspaceRegistry(tmp_path / "device")
    store = registry.store(registry.open(root).id)
    [entry] = store.list_entries("", 0, 10)["entries"]
    operation_id = str(uuid4())
    store.field(entry["id"], "备注", "AI", operation_id, 0, source={"model": "fixture"})
    store.tag(entry["id"], "人工分类", str(uuid4()), 1)
    restored = store.undo(entry["id"], operation_id, str(uuid4()), 2)
    assert restored["fields"] == {}
    assert restored["tags"] == ["人工分类"]
