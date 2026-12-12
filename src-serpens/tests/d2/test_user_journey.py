from time import monotonic, sleep
from uuid import uuid4

from tagfile.ai.analyze import AnalysisService
from tagfile.jobs import Jobs
from tagfile.sync.service import SyncService
from tagfile.workspace.registry import WorkspaceRegistry


def test_two_device_journey_keeps_spaces_sources_and_link_identity(tmp_path):
    directories = {name: tmp_path / name for name in ("A", "B", "receiver", "external")}
    for folder in directories.values():
        folder.mkdir()
    for name in ("A", "B"):
        (directories[name] / "notes.txt").write_text("Mountain cabin", encoding="utf-8")
    (directories["external"] / "photo.txt").write_text("Only after migration", encoding="utf-8")
    device_a, device_b = tmp_path / "device-a", tmp_path / "device-b"
    source_registry, receiver_registry = WorkspaceRegistry(device_a), WorkspaceRegistry(device_b)
    source_id = source_registry.open(directories["A"]).id
    private_id = source_registry.open(directories["B"]).id
    source_store = source_registry.store(source_id)
    link = source_store.links.add(directories["external"], "", str(uuid4()))
    a, b = SyncService(device_a, source_registry.store), SyncService(device_b, receiver_registry.store)
    a_id, b_id = a.identity(), b.identity()
    jobs = Jobs(device_a)

    def suggest(config, prompt, extraction, progress):
        return {"items": [{"kind": "tag", "key": "山景", "value": "山景",
                           "evidence": {"segment": 1, "excerpt": "cabin"}}]}

    ai = AnalysisService(device_a, source_registry, jobs, request_model=suggest)
    ai.configure("text", "http://127.0.0.1:53219/v1", "fixture-model")
    try:
        b.pair(a_id["certificate"], a_id["deviceId"], **a.listen())
        a.pair(b_id["certificate"], b_id["deviceId"], "127.0.0.1", 1)
        a.share(source_id, b_id["deviceId"])
        assert b.spaces(a_id["deviceId"]) == [source_id]
        assert private_id not in b.spaces(a_id["deviceId"])
        b.accept(source_id, a_id["deviceId"], directories["receiver"])
        receiver_registry.open(directories["receiver"])
        receiver_store = receiver_registry.store(source_id)
        b.sync(source_id, a_id["deviceId"])
        assert not (directories["receiver"] / "photo.txt").exists()
        received = receiver_store.list_entries("", 0, 50)["entries"]
        [remote_link] = [row for row in received if row["kind"] == "link"]
        assert remote_link["id"] == link["id"]
        receiver_store.field(remote_link["id"], "备注", "离线备注", str(uuid4()), remote_link["revision"])
        source_store.links.materialize(link["id"], "旅行照片", str(uuid4()))

        [local_entry] = source_store.list_entries("", 0, 50, "notes.txt")["entries"]
        job = ai.analyze(source_id, [local_entry["id"]])
        source_registry.activate(private_id)
        deadline = monotonic() + 8
        while monotonic() < deadline:
            result = jobs.get(source_id, job["id"])
            if result["status"] not in {"queued", "running"}:
                break
            sleep(0.025)
        assert result["status"] == "completed", result
        [suggestion] = ai.suggestions(source_id)
        ai.review(source_id, suggestion["id"], "accept")
        assert ai.suggestions(private_id) == []

        b.sync(source_id, a_id["deviceId"])
        assert (directories["receiver"] / "旅行照片" / "photo.txt").read_text(encoding="utf-8") == "Only after migration"
        receiver_store.index_path.unlink(missing_ok=True)
        [synced] = receiver_store.list_entries("", 0, 50, "+山景")["entries"]
        assert synced["sources"]["tags"]["山景"]["model"] == "fixture-model"
        [materialized] = receiver_store.list_entries("", 0, 50, "旅行照片")["entries"][:1]
        assert materialized["id"] == link["id"]
        assert materialized["fields"]["备注"] == "离线备注"
    finally:
        jobs._executor.shutdown(wait=True)
        a.stop()
        b.stop()
