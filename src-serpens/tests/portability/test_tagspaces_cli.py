from os import environ
from subprocess import run
from uuid import uuid4

import pytest

from tagfile.catalog.compat import Sidecar
from tagfile.workspace.registry import WorkspaceRegistry


def test_tagspaces_cli_round_trip(tmp_path):
    tscmd = environ.get("TAGSPACES_CLI_JS")
    if not tscmd:
        pytest.skip("set TAGSPACES_CLI_JS to the official TagSpaces CLI JavaScript entry point")

    def cli(*arguments):
        return run(
            ["node", tscmd, *map(str, arguments)], capture_output=True, check=True,
            encoding="utf-8", errors="replace", timeout=30,
        ).stdout

    root = tmp_path / "files"
    root.mkdir()
    renamed = root / "renamed.txt"
    annotated = root / "annotated.txt"
    folder = root / "folder"
    renamed.write_text("filename content", encoding="utf-8")
    annotated.write_text("sidecar content", encoding="utf-8")
    folder.mkdir()
    cli("tag", renamed, "-t", "original", "-m", "rename")
    cli("tag", annotated, folder, "-t", "original", "-m", "sidecar")
    cli("describe", annotated, "-d", "description from TagSpaces")

    registry = WorkspaceRegistry(tmp_path / "device")
    store = registry.store(registry.open(root).id)
    entries = {entry["path"]: entry for entry in store.list_entries("", 0, 10, "+original")["entries"]}
    filename_entry = next(entry for name, entry in entries.items() if name.startswith("renamed"))
    store.catalog.configure("filename", " ", "")
    updated = store.tag(filename_entry["id"], "tagfile", str(uuid4()), filename_entry["revision"])
    assert (root / updated["path"]).read_text(encoding="utf-8") == "filename content"
    store.catalog.configure("sidecar", " ", "")
    for path in ("annotated.txt", "folder"):
        entry = entries[path]
        store.tag(entry["id"], "tagfile", str(uuid4()), entry["revision"])
    assert Sidecar(annotated).read()["description"] == "description from TagSpaces"
    assert annotated.read_text(encoding="utf-8") == "sidecar content"

    cli("indexer", root, "--force")
    output = cli("search", root, "-q", "+original +tagfile", "--search-type", "strict")
    assert updated["path"] in output
    assert "annotated.txt" in output
    assert "folder" in output
