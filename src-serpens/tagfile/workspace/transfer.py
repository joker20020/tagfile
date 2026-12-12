from pathlib import PurePosixPath
import shutil
from uuid import UUID, uuid5

from ..catalog.compat import Sidecar
from .files import _identity, inventory, publish_verified, staged_copy
from .migration import fingerprint
from .records import read_json, write_json


def _assert_available(target):
    if any(child.name.casefold() == target.name.casefold() for child in target.parent.iterdir()):
        raise FileExistsError(target)


def _entry_snapshot(store, origin, operation):
    metadata = store._metadata(store._internal)
    rows = {}
    for path in dict.fromkeys((origin, *inventory(origin))):
        relative = path.relative_to(origin)
        if ".ts" in {part.casefold() for part in relative.parts}:
            continue
        key = relative.as_posix()
        entry = store._entry(path, metadata)
        rows[key] = {"entry": entry, "id": str(uuid5(operation, key))}
    return rows


def _root_sidecar(path):
    if path.is_file():
        sidecar = Sidecar(path)
        data = sidecar.read()
        if sidecar.path.is_file():
            return data
    return None


def _check_sidecar(path, expected):
    sidecar = Sidecar(path)
    data = sidecar.read()
    if sidecar.path.exists() and data != expected:
        raise FileExistsError(sidecar.path)
    return sidecar


def _clear_staging(path):
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def transfer_entry(source, destination, entry_id, directory, action, operation_id, progress):
    if source.workspace_id == destination.workspace_id or action not in {"copy", "move"}:
        raise ValueError("请选择另一个工作空间及复制或移动操作")
    operation = UUID(operation_id)
    request = {"sourceWorkspaceId": source.workspace_id, "entryId": entry_id, "directory": directory, "action": action}
    first, second = sorted((source, destination), key=lambda store: store.workspace_id)
    with first._lock, second._lock:
        source._internal
        intent = destination.files._private_path("workspace-transfers", operation_id)
        if intent.exists():
            state = read_json(intent)
            if state["request"] != request:
                raise ValueError("操作 ID 已用于其他请求")
            if "result" in state:
                return state["result"]
            origin = source._resolve(state["source"])
            target = destination.files.destination(state["destination"])
        else:
            origin = source.entry_path(entry_id)
            parent = destination._resolve(directory)
            if not parent.is_dir():
                raise NotADirectoryError(parent)
            relative = (PurePosixPath(directory) / origin.name).as_posix()
            target = destination.files.destination(relative)
            _assert_available(target)
            state = {
                "request": request, "status": "prepared", "source": origin.relative_to(source.root).as_posix(),
                "destination": relative, "sourceIdentity": _identity(origin), "sourceDigest": fingerprint(origin),
                "rows": _entry_snapshot(source, origin, operation), "sidecar": _root_sidecar(origin),
            }
            write_json(intent, state)

        verified = destination.files._private_path("transfer-verified", operation_id)
        if state["status"] == "prepared":
            _assert_available(target)
            if state["sidecar"] is not None:
                _check_sidecar(target, state["sidecar"])
            _verify_origin(source, origin, operation, state)
            staging = destination.files._private_path("transfer-staging", operation_id)
            _clear_staging(staging)
            _clear_staging(verified)
            verified.parent.mkdir(parents=True, exist_ok=True)
            staged_copy(origin, verified, staging, progress)
            for relative, row in state["rows"].items():
                if row["entry"]["kind"] == "link":
                    descriptor_path = verified / relative if relative != "." else verified
                    descriptor = read_json(descriptor_path)
                    write_json(descriptor_path, {**descriptor, "entryId": row["id"]})
            state.update(status="verified", identity=_identity(verified), digest=fingerprint(verified))
            write_json(intent, state)
        if state["status"] == "verified":
            progress()
            if verified.exists():
                _assert_available(target)
                if fingerprint(verified) != state["digest"]:
                    raise ValueError("已校验的暂存文件发生变化")
            publish_verified(verified, target, state["identity"])
            state["status"] = "published"
            write_json(intent, state)

        if _identity(target) != state["identity"] or fingerprint(target) != state["digest"]:
            raise ValueError("已复制的目标内容发生变化，操作已停止")
        unbound = _record_destination(source, destination, target, operation, state)
        if action == "move":
            progress()
            if origin.exists():
                _verify_origin(source, origin, operation, state)
            source.files.recycle(entry_id, str(uuid5(operation, "recycle")))

        result = {"sourceWorkspaceId": source.workspace_id, "destinationWorkspaceId": destination.workspace_id,
                  "entryId": state["rows"]["."]["id"], "path": state["destination"], "unboundLinks": unbound}
        write_json(intent, {**state, "status": "complete", "result": result})
        return result


def _verify_origin(source, origin, operation, state):
    if (_identity(origin) != state["sourceIdentity"] or fingerprint(origin) != state["sourceDigest"]
            or _root_sidecar(origin) != state["sidecar"] or _entry_snapshot(source, origin, operation) != state["rows"]):
        raise ValueError("源文件或元数据已改变，原件保留")


def _record_destination(source, store, target, operation, state):
    if state["sidecar"] is not None:
        sidecar = _check_sidecar(target, state["sidecar"])
        if not sidecar.path.exists():
            write_json(sidecar.path, state["sidecar"])
    unbound = []
    for relative, row in state["rows"].items():
        path = store._resolve((PurePosixPath(state["destination"]) / relative).as_posix())
        previous = row["entry"]
        observed = store._entry(path, {})
        entry = {**previous, "id": row["id"], "revision": 0, "path": observed["path"], "name": observed["name"],
                 "externalTags": observed["externalTags"], "filesystemId": observed["filesystemId"]}
        store.record(entry, {"transfer": str(operation), "path": entry["path"]}, str(uuid5(operation, f"record:{relative}")))
        store.remember(entry["id"], entry["path"])
        if entry["kind"] == "link":
            try:
                bound_target = source.links._bound_target(previous["id"], previous["targetKind"])
                store.links.bind(entry["id"], bound_target)
            except (OSError, ValueError):
                unbound.append(entry["id"])
    return unbound
