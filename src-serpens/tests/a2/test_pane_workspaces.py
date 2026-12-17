import json
from time import monotonic, sleep
from uuid import uuid4

import pytest

from serpens import CommandContext
from tagfile.app import create_app


@pytest.fixture
def panes(tmp_path):
    roots = [tmp_path / name for name in ("left", "right", "replacement")]
    for root in roots:
        root.mkdir()
    choices = iter(roots)
    app = create_app(pick_folder=lambda: next(choices, None), device_dir=tmp_path / "device")
    context = CommandContext()

    def invoke(command, **params):
        return app.commands[command].handler(context=context, **params)

    return roots, invoke


def entries(invoke, workspace, directory=""):
    return invoke("entries.list", scope="active", workspaceId=workspace, directory=directory,
                  offset=0, limit=50, query="")["entries"]


def wait_job(invoke, workspace, job_id):
    deadline = monotonic() + 8
    while monotonic() < deadline:
        job = invoke("jobs.get", scope="active", workspaceId=workspace, jobId=job_id)
        if job["status"] not in {"queued", "running"}:
            return job
        sleep(0.02)
    pytest.fail("Transfer job did not finish")


def test_pane_selection_retires_only_the_previous_slot(panes):
    _, invoke = panes
    left, right = (invoke("workspace.choosePane", action="open", side=side)["id"] for side in ("left", "right"))
    assert entries(invoke, left) == entries(invoke, right) == []
    replacement = invoke("workspace.choosePane", action="open", side="left")["id"]
    assert entries(invoke, right) == []
    with pytest.raises(PermissionError):
        entries(invoke, left)
    assert invoke("workspace.choosePane", action="open", side="right") is None
    assert invoke("workspace.list", scope="active")["panes"] == {"left": replacement, "right": right}
    invoke("workspace.forget", scope="active", workspaceId=replacement)
    assert entries(invoke, right) == []
    assert invoke("workspace.list", scope="active")["panes"] == {"right": right}
    assert invoke("workspace.openPane", scope="active", workspaceId=left, side="left")["id"] == left
    assert entries(invoke, left) == entries(invoke, right) == []


def test_close_last_tab_only_releases_its_pane(panes):
    _, invoke = panes
    identity = invoke("workspace.choosePane", action="open", side="left")["id"]
    invoke("workspace.openPane", scope="active", workspaceId=identity, side="right")
    invoke("workspace.closePane", scope="active", workspaceId=identity, side="left")
    assert entries(invoke, identity) == []
    with pytest.raises(PermissionError):
        invoke("workspace.closePane", scope="active", workspaceId=identity, side="left")
    invoke("workspace.closePane", scope="active", workspaceId=identity, side="right")
    with pytest.raises(PermissionError):
        entries(invoke, identity)
    state = invoke("workspace.list", scope="active")
    assert not state["panes"]
    assert [item["id"] for item in state["workspaces"]] == [identity]


def test_transfer_move_preserves_child_metadata_and_is_retryable(panes):
    roots, invoke = panes
    left, right = (invoke("workspace.choosePane", action="open", side=side)["id"] for side in ("left", "right"))
    source = roots[0] / "directory"
    source.mkdir()
    source_file = source / "photo.txt"
    source_file.write_text("sample", encoding="utf-8")
    [directory] = entries(invoke, left)
    [photo] = entries(invoke, left, "directory")
    tagged = invoke("tags.apply", scope="active", workspaceId=left, entryId=photo["id"],
                    tag="trip", remove=False, operationId=str(uuid4()), expectedRevision=photo["revision"])
    invoke("fields.set", scope="active", workspaceId=left, entryId=photo["id"], name="Notes", value="archive",
           operationId=str(uuid4()), expectedRevision=tagged["revision"])
    args = dict(scope="active", workspaceId=left, destinationWorkspaceId=right,
                entryId=directory["id"], directory="", action="move", operationId=str(uuid4()))
    blocked = roots[1] / "directory"
    blocked.mkdir()
    failed = invoke("entries.transfer", **args)
    assert wait_job(invoke, right, failed["id"])["status"] == "failed"
    assert source_file.read_text(encoding="utf-8") == "sample"
    assert blocked.is_dir()
    blocked.rmdir()
    moved = invoke("entries.transfer", **args)
    completed = wait_job(invoke, right, moved["id"])
    assert completed["status"] == "completed", completed
    assert not source.exists()
    [result] = entries(invoke, right, "directory")
    assert result["tags"] == ["trip"] and result["fields"] == {"Notes": "archive"}
    assert (roots[1] / "directory" / "photo.txt").read_text(encoding="utf-8") == "sample"
    assert invoke("entries.trash", scope="active", workspaceId=left)[0]["id"] == directory["id"]
    retried = invoke("entries.transfer", **args)
    assert wait_job(invoke, right, retried["id"])["status"] == "completed"
    assert entries(invoke, right, "directory") == [result]


def test_link_copy_rebinds_descriptor_without_copying_linked_content(panes):
    roots, invoke = panes
    left, right = (invoke("workspace.choosePane", action="open", side=side)["id"] for side in ("left", "right"))
    original = roots[2] / "external.txt"
    original.write_text("external", encoding="utf-8")
    link = invoke("links.choose", scope="active", workspaceId=left, directory="", kind="directory", entryId="",
                  operationId=str(uuid4()))
    job = invoke("entries.transfer", scope="active", workspaceId=left, destinationWorkspaceId=right,
                 entryId=link["id"], directory="", action="copy", operationId=str(uuid4()))
    completed = wait_job(invoke, right, job["id"])
    assert completed["status"] == "completed", completed
    [copied] = entries(invoke, right)
    assert copied["kind"] == "link" and copied["id"] != link["id"]
    descriptor = json.loads((roots[1] / copied["path"]).read_text(encoding="utf-8"))
    assert descriptor["entryId"] == copied["id"]
    [intent] = list((roots[1] / ".tagfile" / "workspace-transfers").iterdir())
    assert "binding" not in json.loads(intent.read_text(encoding="utf-8"))["rows"]["."]
    assert not (roots[1] / original.name).exists()
    content = invoke("links.browse", scope="active", workspaceId=right, entryId=copied["id"], path="", offset=0, limit=10)
    assert [entry["name"] for entry in content["entries"]] == [original.name]


def test_move_leaves_both_copies_if_source_recycling_fails(panes, monkeypatch):
    from tagfile.workspace.files import FileManager

    roots, invoke = panes
    left, right = (invoke("workspace.choosePane", action="open", side=side)["id"] for side in ("left", "right"))
    (roots[0] / "source.txt").write_text("fixture", encoding="utf-8")
    [entry] = entries(invoke, left)
    args = dict(scope="active", workspaceId=left, destinationWorkspaceId=right,
                entryId=entry["id"], directory="", action="move", operationId=str(uuid4()))

    def interrupted(*_):
        raise OSError("source locked")

    with monkeypatch.context() as failure:
        failure.setattr(FileManager, "recycle", interrupted)
        job = invoke("entries.transfer", **args)
        assert wait_job(invoke, right, job["id"])["error"] == "source locked"
    assert all((root / "source.txt").read_text(encoding="utf-8") == "fixture" for root in roots[:2])
    retried = invoke("entries.transfer", **args)
    assert wait_job(invoke, right, retried["id"])["status"] == "completed"
    assert not (roots[0] / "source.txt").exists()
