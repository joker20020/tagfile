from threading import Event
from time import monotonic, sleep
from uuid import uuid4

import pytest

from tagfile.jobs import Jobs
from tagfile.workspace.registry import WorkspaceRegistry


def await_job(jobs, job):
    until = monotonic() + 8
    while monotonic() < until:
        job = jobs.get(job["workspaceId"], job["id"])
        if job["status"] not in {"queued", "running"}:
            return job
        sleep(0.02)
    pytest.fail(f"AI job did not finish: {job}")


@pytest.fixture
def setup(tmp_path):
    from tagfile.ai.analyze import AnalysisService

    directory = tmp_path / "device"
    registry = WorkspaceRegistry(directory)
    jobs = Jobs(directory)
    calls = []

    def request(config, prompt, extraction, progress):
        calls.append((config.model, extraction.role))
        return {"items": [
            {"kind": "tag", "key": "hiking", "value": "hiking", "evidence": {"segment": 1, "excerpt": "cabin"}},
            {"kind": "field", "key": fields["a"]["id"], "value": "outdoors", "evidence": {"segment": 1, "excerpt": "cabin"}},
            {"kind": "field", "key": "invented", "value": "unsafe", "evidence": {"segment": 1, "excerpt": "cabin"}},
        ]}

    service = AnalysisService(directory, registry, jobs, request_model=request)
    service.configure("text", "http://127.0.0.1:1234/v1", "text-model")
    rows, fields = {}, {}
    for name in ("a", "b"):
        root = tmp_path / name
        (root / "trip").mkdir(parents=True)
        (root / "trip" / "notes.txt").write_text("Mountain cabin", encoding="utf-8")
        space = registry.open(root)
        store = registry.store(space.id)
        fields[name] = store.catalog.define_field({"name": "scene", "type": "enum", "options": ["outdoors", "manual"]})
        folder = store.list_entries("", 0, 20)["entries"][0]
        entry = store.list_entries("trip", 0, 20)["entries"][0]
        rows[name] = (space, store, folder, entry)
    yield service, jobs, rows, fields, calls
    jobs._executor.shutdown(wait=True)


def current(store, entry):
    return store._entry(store.entry_path(entry["id"]), store._metadata(store._internal))


def test_review_applies_one_suggestion_preserves_source_and_rejects_unknown_fields(setup):
    service, jobs, rows, fields, calls = setup
    space, store, folder, entry = rows["a"]
    job = await_job(jobs, service.analyze(space.id, [entry["id"]]))
    assert job["status"] == "completed", job
    assert calls == [("text-model", "text")]
    assert current(store, entry)["tags"] == []
    results = service.suggestions(space.id, entry["id"])
    assert {row["key"] for row in results} == {"hiking", fields["a"]["id"]}
    field = next(row for row in results if row["kind"] == "field")
    result = service.review(space.id, field["id"], "accept")
    assert result["status"] == "committed"
    latest = current(store, entry)
    assert latest["tags"] == []
    assert latest["fields"] == {"scene": "outdoors"}
    assert latest["sources"]["fields"]["scene"]["model"] == "text-model"
    assert result["evidence"]["excerpt"] == "cabin"
    assert service.review(space.id, field["id"], "undo")["status"] == "undone"
    assert current(store, entry)["fields"] == {}


def test_old_suggestion_becomes_stale_when_contents_change(setup):
    service, jobs, rows, _, _ = setup
    space, store, folder, entry = rows["a"]
    await_job(jobs, service.analyze(space.id, [entry["id"]]))
    tag = next(row for row in service.suggestions(space.id) if row["kind"] == "tag")
    store.entry_path(entry["id"]).write_text("Completely different", encoding="utf-8")

    result = service.review(space.id, tag["id"], "accept")

    assert result["status"] == "stale"
    assert current(store, entry)["tags"] == []


def test_directory_auto_write_is_deduplicated_and_isolated(setup):
    service, jobs, rows, fields, calls = setup
    a, store, folder, entry = rows["a"]
    b, other, _, other_entry = rows["b"]
    store.catalog.collection(32)
    service.permission(a.id, folder["id"], True, True)
    service.registry.activate(b.id)
    first = await_job(jobs, service.analyze(a.id, [], directory_id=folder["id"], background=True))
    second = await_job(jobs, service.analyze(a.id, [entry["id"]]))

    assert first["status"] == second["status"] == "completed"
    assert calls == [("text-model", "text")]
    assert current(store, entry)["fields"] == {"scene": "outdoors"}
    assert current(store, entry)["tags"] == ["hiking"]
    assert current(other, other_entry)["fields"] == {}
    assert service.suggestions(b.id) == []


def test_cancellation_after_provider_reply_leaves_no_suggestions(setup):
    service, jobs, rows, _, _ = setup
    space, _, _, entry = rows["a"]
    entered = Event()
    released = Event()
    request = service.request_model

    def wait_for_cancel(*args):
        entered.set()
        assert released.wait(5)
        return request(*args)

    service.request_model = wait_for_cancel
    job = service.analyze(space.id, [entry["id"]])
    assert entered.wait(5)
    jobs.cancel(space.id, job["id"])
    released.set()

    assert await_job(jobs, job)["status"] == "cancelled"
    assert service.suggestions(space.id) == []


def test_preview_prevents_sending_changed_file_content(setup):
    service, jobs, rows, _, calls = setup
    space, store, _, entry = rows["a"]
    approval = service.preview(space.id, [entry["id"]])
    store.entry_path(entry["id"]).write_text("New content after review", encoding="utf-8")

    job = await_job(jobs, service.analyze(space.id, [entry["id"]], preview_token=approval["token"]))

    assert calls == []
    assert job["result"]["entries"][0]["status"] == "stale"


def test_preview_does_not_authorize_later_additions_to_a_directory(setup):
    service, jobs, rows, _, calls = setup
    space, store, folder, entry = rows["a"]
    approval = service.preview(space.id, [], directory_id=folder["id"])
    (store.root / "trip" / "new.txt").write_text("Unreviewed content", encoding="utf-8")

    job = await_job(jobs, service.analyze(space.id, [], directory_id=folder["id"], preview_token=approval["token"]))

    assert calls == [("text-model", "text")]
    assert [result["entryId"] for result in job["result"]["entries"]] == [entry["id"]]


def test_background_analysis_preserves_manual_field_and_previously_rejected_tag(setup):
    service, jobs, rows, _, _ = setup
    space, store, folder, entry = rows["a"]
    await_job(jobs, service.analyze(space.id, [entry["id"]]))
    tag = next(row for row in service.suggestions(space.id) if row["kind"] == "tag")
    service.review(space.id, tag["id"], "reject")
    store.field(entry["id"], "scene", "manual", str(uuid4()), entry["revision"])
    service.permission(space.id, folder["id"], True, True)
    store.entry_path(entry["id"]).write_text("A different cabin", encoding="utf-8")

    job = await_job(jobs, service.analyze(space.id, [], directory_id=folder["id"], background=True))

    assert job["status"] == "completed", job
    assert current(store, entry)["fields"] == {"scene": "manual"}
    assert current(store, entry)["tags"] == []
    assert [row["status"] for row in service.suggestions(space.id) if row["kind"] == "tag"] == ["rejected"]


def test_external_link_permission_does_not_follow_rebinding(setup, tmp_path):
    service, jobs, rows, _, calls = setup
    space, store, _, _ = rows["a"]
    original = tmp_path / "external.txt"
    updated = tmp_path / "updated.txt"
    original.write_text("One cabin", encoding="utf-8")
    updated.write_text("Another cabin", encoding="utf-8")
    linked = store.links.add(original, "trip", str(uuid4()))

    unauthorized = await_job(jobs, service.analyze(space.id, [linked["id"]]))
    assert unauthorized["status"] == "failed"
    assert calls == []
    service.permission(space.id, linked["id"], False, False, True)
    approved = service.preview(space.id, [linked["id"]])
    assert approved["token"]
    store.links.bind(linked["id"], updated)

    rebound = await_job(jobs, service.analyze(space.id, [linked["id"]], preview_token=approved["token"]))

    assert rebound["status"] == "failed"
    assert calls == []


def test_undo_cannot_remove_a_later_suggestion_for_the_same_field(setup):
    service, jobs, rows, fields, _ = setup
    space, store, _, entry = rows["a"]
    request = service.request_model

    def with_alternative(*args):
        result = request(*args)
        result["items"].append({"kind": "field", "key": fields["a"]["id"], "value": "manual",
                                "evidence": {"segment": 1, "excerpt": "cabin"}})
        return result

    service.request_model = with_alternative
    await_job(jobs, service.analyze(space.id, [entry["id"]]))
    field_choices = {row["value"]: row["id"] for row in service.suggestions(space.id) if row["kind"] == "field"}
    service.review(space.id, field_choices["outdoors"], "accept")
    service.review(space.id, field_choices["manual"], "accept")

    with pytest.raises(ValueError, match="已被修改"):
        service.review(space.id, field_choices["outdoors"], "undo")

    assert current(store, entry)["fields"] == {"scene": "manual"}
