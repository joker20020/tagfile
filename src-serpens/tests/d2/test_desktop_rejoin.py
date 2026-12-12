from time import monotonic, sleep

import pytest
from serpens.runtime import CommandContext

from tagfile.app import create_app
from tagfile.sync.service import SyncService
from tagfile.workspace.registry import WorkspaceRegistry


def test_join_command_switches_roots_and_rebuilds_from_the_owner(tmp_path):
    root, first, fresh = [tmp_path / name for name in ("owner", "receiver-old", "receiver-new")]
    for folder in (root, first, fresh):
        folder.mkdir()
    (root / "current.txt").write_text("owner checkpoint", encoding="utf-8")
    owner_dir, receiver_dir = tmp_path / "owner-device", tmp_path / "receiver-device"
    owner_registry = WorkspaceRegistry(owner_dir)
    workspace = owner_registry.open(root)
    owner = SyncService(owner_dir, owner_registry.store)
    pick = iter([first, fresh])
    app = create_app(device_dir=receiver_dir, pick_folder=lambda: next(pick))
    context = CommandContext()

    def call(command, **params):
        return app.commands[command].handler(scope="active", context=context, **params)

    def wait_job(job_id):
        deadline = monotonic() + 15
        while monotonic() < deadline:
            job = call("jobs.get", workspaceId=workspace.id, jobId=job_id)
            if job["status"] not in {"queued", "running"}:
                assert job["status"] == "completed", job
                return
            sleep(0.02)
        pytest.fail("Sync job did not finish")

    try:
        receiver_id = call("sync.device", action="state", values={})["deviceId"]
        receiver = call("sync.device", action="state", values={})
        owner_id = owner.identity()
        call("sync.device", action="pair", values={
            "certificate": owner_id["certificate"], "fingerprint": owner_id["deviceId"], **owner.listen(),
        })
        owner.pair(receiver["certificate"], receiver_id, "127.0.0.1", 1)
        owner.share(workspace.id, receiver_id)
        values = {"workspaceId": workspace.id, "deviceId": owner_id["deviceId"]}
        joined = call("sync.device", action="join", values=values)
        assert joined["path"] == str(first)
        assert not joined["rejoin"]
        initial = call("sync.workspace", workspaceId=workspace.id, action="sync", values=values)
        wait_job(initial["id"])
        assert (first / "current.txt").read_text(encoding="utf-8") == "owner checkpoint"
        owner.revoke(workspace.id, receiver_id)
        (first / "current.txt").write_text("unshared edit", encoding="utf-8")
        owner.share(workspace.id, receiver_id)
        rejoined = call("sync.device", action="join", values=values)
        assert rejoined["rejoin"]
        assert rejoined["path"] == str(fresh)
        [job] = [job for job in call("jobs.list", workspaceId=workspace.id) if job["id"] != initial["id"]]
        wait_job(job["id"])
        assert (fresh / "current.txt").read_text(encoding="utf-8") == "owner checkpoint"
        assert (first / "current.txt").read_text(encoding="utf-8") == "unshared edit"
        receiver_registry = WorkspaceRegistry(receiver_dir)
        receiver_registry.forget(workspace.id)
        with pytest.raises(ValueError, match="已被替换"):
            receiver_registry.open(first)
    finally:
        owner.stop()
