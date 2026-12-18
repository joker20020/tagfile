from hashlib import file_digest
import logging
from pathlib import PurePosixPath
from shutil import rmtree
from uuid import uuid4

from ..workspace.records import read_json, write_json
from .checkpoints import (
    Journal, acknowledgement, dominates, issue_retirement, schema_id, validate_acknowledgement, validate_path,
)
from .conflicts import find_conflicts
from .membership import active, uuid_string
from .merge import merged_entries, row_from_registers
from .transfer import BlockStore


PORTABLE = ("path", "directory", "kind", "deleted", "sources", "content", "link", "description")


def delta(before, after):
    result = {key: after[key] for key in PORTABLE if key in after and after[key] != before.get(key)}
    if not before.get("description") and not after.get("description"):
        result.pop("description", None)
    fields_before, fields_after = before.get("fields", {}), after.get("fields", {})
    for field in fields_before.keys() | fields_after.keys():
        old = [field in fields_before, fields_before.get(field)]
        new = [field in fields_after, fields_after.get(field)]
        if old != new:
            result[f"field:{field}"] = new
    old_tags, new_tags = set(before.get("tags", [])), set(after.get("tags", []))
    result.update({f"tag:{tag}": tag in new_tags for tag in old_tags ^ new_tags})
    if "deleted" in after and after["deleted"] and before.get("deleted") is not True:
        result["deleted"] = True
    return result


def current_file(path):
    return path.is_file() and not (path.is_symlink() or path.is_junction() or path.is_mount())


def stat_identity(path):
    stat = path.stat()
    return [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns]


class Replica:
    def __init__(self, directory, workspace_id, device, store, private_root, membership=None):
        self.store = store
        self.workspace_id = workspace_id
        self.private_root = private_root
        if store.root.is_relative_to(self.private_root):
            raise ValueError("含有设备私有数据的目录不能作为同步工作空间")
        self.local_path = directory / "local.json"
        self.local = read_json(self.local_path) if self.local_path.exists() else {
            "rules": {}, "physical": {}, "copies": {}, "metadataReady": False,
        }
        self.local.setdefault("evicted", {})
        self.local.setdefault("holds", {})
        self.local.setdefault("releases", {})
        self.local.setdefault("tombstoneTimes", {})
        self.local.setdefault("purged", [])
        self.journal = Journal(directory / "journal.json", workspace_id, device, membership)
        self.blocks = BlockStore(directory / "blocks")

    def save(self):
        self.journal.save()
        write_json(self.local_path, self.local)

    def project(self):
        registers = merged_entries(envelope["value"] for envelope in self.journal.live())
        entries = {id_: row_from_registers(id_, props) for id_, props in registers.items()
                   if {"path", "directory", "kind"} <= props.keys()}
        conflicts = find_conflicts(self.workspace_id, entries, registers)
        return entries, conflicts

    def _catalog(self):
        id_ = schema_id(self.workspace_id)
        registers = merged_entries(envelope["value"] for envelope in self.journal.live()
                                   if envelope["value"]["entryId"] == id_)
        return {key.removeprefix("catalog:"): register[0][1] for key, register in registers.get(id_, {}).items()}

    def capture(self):
        store = self.store
        internal = store._internal
        self._finish_evictions()
        self.purge_retired()
        history = sorted((item for item in store._history(internal) if item["actor"] == store.actor),
                         key=lambda item: item["sequence"])
        for change in history:
            operation = change["operationId"]
            if operation in self.journal.captured:
                continue
            before = change.get("before") or {}
            record = change["entry"]
            changes = delta(before, record)
            action = change["request"].get("change", {})
            if "tag" in action or "tags" in action:
                labels = action["tags"] if "tags" in action else [action["tag"]]
                changes.update({f"tag:{label}": not action["remove"] for label in labels})
            if changes:
                self.journal.append(record["id"], changes, operation)
            self.journal.captured.add(operation)
        snapshot = store.listing_snapshot(refresh=True)
        current, _ = self.project()
        found = set()
        pending = [store.root]
        physical = self.local["physical"]
        while pending:
            parent = pending.pop()
            for path in sorted(parent.iterdir(), key=lambda path: path.name):
                if path.name.casefold() in {".tagfile", ".ts"} or path.is_symlink() or path.is_junction() or path.is_mount():
                    continue
                if path == self.private_root:
                    continue
                relative = path.relative_to(store.root).as_posix()
                if relative in self.local["copies"]:
                    continue
                if not (path.is_dir() or current_file(path)):
                    continue
                try:
                    validate_path(relative)
                except ValueError:
                    continue
                item = store._entry(path, snapshot.metadata, snapshot=snapshot)
                entry = item["id"]
                if entry in self.journal.retirements:
                    entry = str(uuid4())
                    item["id"] = entry
                    if item["kind"] == "link":
                        descriptor = store.links._descriptor(path)
                        write_json(path, {**descriptor, "entryId": entry})
                    portable = {**item, "revision": max(item["revision"], 1)}
                    write_json(internal / "entries" / f"{entry}.json", portable)
                previous = current.get(entry, {})
                prior = physical.get(entry, {})
                found.add(entry)
                expected_stat = stat_identity(path)
                if item["directory"]:
                    pending.append(path)
                elif item["kind"] == "link":
                    descriptor = store.links._descriptor(path)
                    item["link"] = {key: descriptor[key] for key in ("version", "entryId", "targetKind", "name")}
                elif prior.get("stat") == expected_stat and prior.get("content") is not None:
                    item["content"] = prior["content"]
                else:
                    item["content"] = self.blocks.scan(path)
                physical[entry] = {key: item[key] for key in ("path", "directory", "kind", "content", "link") if key in item}
                physical[entry]["stat"] = expected_stat
                # Differences in core metadata are captured via the local operation log.
                if previous:
                    item["tags"], item["fields"] = previous["tags"], previous["fields"]
                    item["sources"] = previous.get("sources", {})
                changes = delta(previous, item)
                if prior:
                    changes = {key: value for key, value in changes.items()
                               if key not in prior or prior[key] != value}
                if changes:
                    self.journal.append(entry, changes)
        for entry in set(physical) - found:
            old = physical[entry]
            if entry in current and not current[entry].get("deleted") and not store._resolve(old["path"]).exists():
                self.journal.append(entry, {"deleted": True})
            del physical[entry]
        catalog = store.catalog.read()
        baseline = self._catalog()
        changes = {f"catalog:{key}": catalog[key] for key in ("groups", "fields")
                   if catalog[key] != baseline.get(key, [])}
        if changes:
            self.journal.append(schema_id(self.workspace_id), changes)
        self.save()

    def selected(self, path, entry_id=None):
        if entry_id is not None and entry_id in self.local["evicted"]:
            return False
        directory = PurePosixPath(path).parent
        for ancestor in [directory, *directory.parents]:
            key = "" if str(ancestor) == "." else str(ancestor)
            if key in self.local["rules"]:
                return self.local["rules"][key]
        return True

    def selected_content(self, entries, conflicts, entry_id=None):
        for id_, entry in entries.items():
            if (not entry.get("deleted") and entry.get("content")
                    and (id_ == entry_id or self.selected(entry["path"], id_))):
                yield entry["content"]
        for conflict in conflicts:
            if conflict["property"] == "content" and (conflict["entryId"] == entry_id or self.selected(conflict["copyPath"])):
                yield from (choice["value"] for choice in conflict["candidates"] if choice["value"] is not None)

    def needed(self, entry_id=None):
        missing = {}
        for manifest in self.selected_content(*self.project(), entry_id):
            missing.update(dict.fromkeys(self.blocks.missing(manifest)))
        return list(missing)

    def authorizes_block(self, digest):
        return any(digest in (envelope["value"]["changes"].get("content") or {}).get("blocks", [])
                   for envelope in self.journal.live()) or any(
                       digest in hold["manifest"]["blocks"] for hold in self.local["holds"].values())

    def receive(self, envelope, membership):
        path = envelope["value"].get("changes", {}).get("path")
        if path is not None:
            validate_path(path)
            if (self.store.root / path).is_relative_to(self.private_root):
                raise PermissionError("同步不能写入设备私有目录")
        self.journal.receive(envelope, membership)

    def collect(self, membership, confirmations, retention, now):
        entries, conflicts = self.project()
        blocked = {conflict["entryId"] for conflict in conflicts}
        blocked.update(hold["claim"]["entryId"] for hold in self.local["holds"].values())
        live_paths = {row["path"] for id_, row in entries.items() if not row.get("deleted") or id_ in blocked}
        records = {}
        for envelope in self.journal.live():
            records.setdefault(envelope["value"]["entryId"], []).append(envelope)
        grants = membership["value"]
        owner = grants["owner"]
        members = {peer for peer in grants["members"] if active(membership, peer)}
        proofs = {**confirmations, owner: acknowledgement(self.journal, membership)}
        verified = {}
        for peer in members & proofs.keys():
            try:
                validate_acknowledgement(proofs[peer], peer, membership)
            except ValueError:
                continue
            verified[peer] = proofs[peer]
        times = {}
        for entry_id, entry in entries.items():
            if not entry.get("deleted"):
                continue
            envelopes = records[entry_id]
            frontier = {}
            for envelope in envelopes:
                record = envelope["value"]
                dependencies = {**record["seen"], record["actor"]: record["sequence"]}
                for actor, sequence in dependencies.items():
                    frontier[actor] = max(frontier.get(actor, 0), sequence)
            previous = self.local["tombstoneTimes"].get(entry_id, {})
            first_seen = previous["at"] if previous.get("frontier") == frontier else now
            times[entry_id] = {"at": first_seen, "frontier": frontier}
            if (entry_id in blocked or now - first_seen < retention or len(envelopes) > 20_000
                    or (entry["directory"] and any(path.startswith(entry["path"] + "/") for path in live_paths))
                    or verified.keys() != members or any(
                        not dominates(proof["value"]["frontier"], frontier) for proof in verified.values())):
                continue
            proof = issue_retirement(self.journal.device, entry_id, first_seen, now, retention, frontier, envelopes,
                                     membership, verified)
            self.journal.retire(proof, membership)
            del times[entry_id]
        if times != self.local["tombstoneTimes"] or set(self.journal.retirements) - set(self.local["purged"]):
            self.local["tombstoneTimes"] = times
            self.save()
        self.purge_retired()

    def purge_retired(self):
        pending = set(self.journal.retirements) - set(self.local["purged"])
        if not pending:
            return
        internal = self.store._internal
        trash_dir = self._local_subdir(internal, "trash")
        recovery_dir = self._local_subdir(internal, "sync-recovery")
        archive = self._local_subdir(internal, "sync-retired-history")
        snapshots = self._local_subdir(internal, "entries")
        history = self._local_subdir(internal, "history")
        for path in history.glob("*/*.json"):
            if path.is_symlink() or path.parent.is_junction() or path.parent.is_symlink() or path.parent.is_mount():
                continue
            change = read_json(path)
            if change["entry"]["id"] in pending:
                archive.mkdir(parents=True, exist_ok=True)
                path.replace(archive / f'{uuid_string(change["operationId"])}.json')
        for id_ in sorted(pending):
            previous = self.local["physical"].pop(id_, None)
            if previous:
                self.store.search.update({"path": previous["path"], "deleted": True})
                try:
                    source = self._safe_target(previous["path"])
                except (PermissionError, ValueError):
                    source = None
                if source is not None and source.exists() and not self.private_root.is_relative_to(source):
                    recovered = recovery_dir / id_
                    if recovered.exists():
                        recovered = recovered.with_name(str(uuid4()))
                    recovered.parent.mkdir(parents=True, exist_ok=True)
                    source.rename(recovered)
            trash = trash_dir / id_
            if trash.is_symlink() or trash.is_junction() or trash.is_mount():
                raise ValueError("墓碑回收区已被重新定向")
            if trash.is_dir():
                rmtree(trash)
            else:
                trash.unlink(missing_ok=True)
            (snapshots / f"{id_}.json").unlink(missing_ok=True)
            self.local["evicted"].pop(id_, None)
            self.local["purged"].append(id_)
        self.save()

    @staticmethod
    def _local_subdir(internal, basename):
        path = internal / basename
        if path.is_symlink() or path.is_junction() or path.is_mount():
            raise ValueError("工作空间内部目录已被重新定向")
        return path

    def _safe_target(self, relative):
        path = self.store._resolve(validate_path(relative))
        if path.is_relative_to(self.private_root):
            raise PermissionError("同步不能写入设备私有目录")
        current = path
        while current != self.store.root:
            if current.exists() and current.is_mount():
                raise ValueError("同步路径通过了挂载边界")
            current = current.parent
        return path

    def _retire_source(self, source, entry_id):
        if source.is_dir():
            recovered = self.store._internal / "sync-recovery" / entry_id
            if recovered.exists():
                raise FileExistsError(recovered)
            recovered.parent.mkdir(parents=True, exist_ok=True)
            source.rename(recovered)
        else:
            source.unlink()

    def local_body(self, entry_id):
        entries, _ = self.project()
        entry = entries.get(entry_id, {})
        manifest = entry.get("content")
        physical = self.local["physical"].get(entry_id, {})
        if not manifest or entry.get("deleted") or physical.get("path") != entry["path"] or physical.get("content") != manifest:
            raise ValueError("本机没有此条目的当前正文")
        path = self._safe_target(entry["path"])
        stamp = stat_identity(path)
        if stamp != physical["stat"] or not current_file(path):
            raise ValueError("本机正文已更改，请重新同步")
        with path.open("rb") as stream:
            actual = file_digest(stream, "sha256").hexdigest()
        if actual != manifest["sha256"] or stat_identity(path) != stamp:
            raise ValueError("本机正文摘要已变更，请重新同步")
        return {"path": entry["path"], "stat": stamp, "manifest": manifest}

    def retain(self, claim):
        body = self.local_body(claim["entryId"])
        manifest = body["manifest"]
        current = self.local["holds"].get(claim["leaseId"])
        if current is not None and current["claim"] != claim:
            raise ValueError("正文保留 ID 已用于其他请求")
        if manifest["sha256"] != claim["sha256"]:
            raise ValueError("请求保留的正文版本不在本机")
        if self.blocks.missing(manifest):
            observed = self.blocks.scan(self._safe_target(body["path"]))
            if observed != manifest:
                raise ValueError("本机正文摘要已变更，请重新同步")
        self.local["holds"][claim["leaseId"]] = {"claim": claim, "manifest": manifest}
        self.save()

    def release(self, lease_id, requester):
        hold = self.local["holds"].get(lease_id)
        if hold is not None and hold["claim"]["requester"] != requester:
            raise PermissionError("只有保留请求的设备可以解除保留")
        self.local["holds"].pop(lease_id, None)
        self.save()

    def can_evict(self, manifest):
        if any(hold["manifest"]["sha256"] == manifest["sha256"] for hold in self.local["holds"].values()):
            raise ValueError("其他设备正依赖本机保留此正文")

    def evict(self, entry_id, body, confirmation):
        if self.local_body(entry_id) != body:
            raise ValueError("本机正文在确认期间变更，请重新同步")
        self.can_evict(body["manifest"])
        self.local["evicted"][entry_id] = {**body, "confirmation": confirmation, "remove": True}
        self.local["physical"].pop(entry_id, None)
        self.save()
        self._finish_evictions()
        if entry_id not in self.local["evicted"]:
            raise ValueError("本机正文在释放期间变更，请重新同步")

    def _finish_evictions(self):
        pending = [(entry_id, body) for entry_id, body in self.local["evicted"].items() if body["remove"]]
        if not pending:
            return
        retained = set()
        for body in [*self.local["physical"].values(), *self.local["holds"].values()]:
            manifest = body.get("manifest") or body.get("content")
            if manifest:
                retained.update(manifest["blocks"])
        _, conflicts = self.project()
        for conflict in conflicts:
            if conflict["property"] == "content":
                for choice in conflict["candidates"]:
                    if choice["value"]:
                        retained.update(choice["value"]["blocks"])
        for entry_id, body in pending:
            try:
                path = self._safe_target(body["path"])
            except (PermissionError, ValueError):
                del self.local["evicted"][entry_id]
                continue
            if path.exists():
                if not current_file(path) or stat_identity(path) != body["stat"]:
                    del self.local["evicted"][entry_id]
                    continue
                with path.open("rb") as stream:
                    digest = file_digest(stream, "sha256").hexdigest()
                if digest != body["manifest"]["sha256"] or stat_identity(path) != body["stat"]:
                    del self.local["evicted"][entry_id]
                    continue
                path.unlink()
            for digest in set(body["manifest"]["blocks"]) - retained:
                self.blocks.discard(digest)
            body["remove"] = False
        self.save()

    def _install_entry(self, entry, previous, requested):
        relative = entry["path"]
        target = self._safe_target(relative)
        source = self._safe_target(previous["path"]) if previous else None
        same = source is not None and source == target
        current = source is not None and source.exists()
        matches = current and (source.is_dir() or stat_identity(source) == previous.get("stat"))
        if current and self.private_root.is_relative_to(source) and (entry.get("deleted") or not same):
            return previous
        if entry.get("deleted"):
            if matches:
                recovery = self.store._internal / "trash" / entry["id"]
                if not recovery.exists():
                    recovery.parent.mkdir(parents=True, exist_ok=True)
                    source.rename(recovery)
                else:
                    return previous
            return None
        if current and not matches:
            return previous
        if target.exists() and not same:
            if not (entry["directory"] and target.is_dir()):
                return previous
        if entry["directory"]:
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists() and matches and source.is_dir():
                source.rename(target)
            else:
                target.mkdir(exist_ok=True)
                if matches and not same and not source.is_dir():
                    self._retire_source(source, entry["id"])
        elif entry["kind"] == "link" and entry.get("link") and target.suffix.casefold() == ".taglink":
            target.parent.mkdir(parents=True, exist_ok=True)
            if not same or not matches or entry["link"] != previous.get("link"):
                write_json(target, entry["link"])
            if matches and not same:
                self._retire_source(source, entry["id"])
        elif (manifest := entry.get("content")) is not None:
            if matches and previous.get("content") == manifest:
                if not same:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    source.rename(target)
            elif not (self.selected(relative, entry["id"]) or requested) or self.blocks.missing(manifest):
                return previous
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                self.blocks.install(manifest, target)
                if matches and not same:
                    self._retire_source(source, entry["id"])
        else:
            return previous
        result = {key: entry[key] for key in ("path", "directory", "kind", "content", "link") if key in entry}
        result["stat"] = stat_identity(target)
        return result

    def apply(self, entry_id=None):
        self.purge_retired()
        entries, conflicts = self.project()
        catalog = self.store.catalog.read()
        merged_catalog = {**catalog, **self._catalog()}
        if catalog != merged_catalog:
            write_json(self.store.catalog.path, merged_catalog)
        physical = self.local["physical"]
        internal = self.store._internal
        before = self.store._metadata(internal)
        changed, removed = set(), set()
        ordered = sorted(entries.values(), key=lambda row: (
            bool(row.get("deleted")),
            (-1 if row.get("deleted") else 1) * row["path"].count("/"),
            not row["directory"], row["path"].casefold(), row["id"],
        ))
        for entry in ordered:
            identity = entry["id"]
            info = self._install_entry(entry, physical.get(identity), identity == entry_id)
            if info is None:
                physical.pop(identity, None)
            else:
                physical[identity] = info
                evicted = self.local["evicted"].get(identity)
                if (identity == entry_id and evicted and not info["directory"] and info["kind"] == "entry"
                        and info.get("content") and info["content"] == entry.get("content")):
                    if info["content"]["sha256"] == evicted["manifest"]["sha256"]:
                        confirmation = evicted["confirmation"]["value"]
                        self.local["releases"][confirmation["leaseId"]] = confirmation["holder"]
                    del self.local["evicted"][identity]
            old = before.get(identity, {})
            portable = {key: entry[key] for key in ("id", "name", "path", "directory", "kind", "tags", "fields")}
            portable["description"] = entry.get("description", "")
            portable["sources"] = entry.get("sources", {})
            portable["deleted"] = bool(entry.get("deleted"))
            if info and info["path"] == entry["path"]:
                portable["filesystemId"] = f"{info['stat'][0]}:{info['stat'][1]}"
            if any(old.get(key) != value for key, value in portable.items()):
                portable["revision"] = old.get("revision", 0) + 1
                write_json(internal / "entries" / f"{identity}.json", portable)
                changed.add(entry["path"])
                if old and old["path"] != entry["path"]:
                    removed.add(old["path"])
                if portable["deleted"]:
                    removed.add(entry["path"])
        self.store._index_rows([row for row in ordered if not row.get("deleted")])
        copies = []
        for conflict in conflicts:
            if conflict["property"] != "content":
                continue
            for index, candidate in enumerate(conflict["candidates"][1:], start=1):
                manifest = candidate["value"]
                relative = conflict["copyPath"]
                if index > 1:
                    path = PurePosixPath(relative)
                    relative = str(path.with_name(f"{path.stem}-{index}{path.suffix}"))
                if manifest is None or self.blocks.missing(manifest):
                    continue
                path = self._safe_target(relative)
                if not path.exists() and (self.selected(relative) or entry_id == conflict["entryId"]):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    self.blocks.install(manifest, path)
                    self.local["copies"][relative] = manifest["sha256"]
                if path.is_file():
                    copies.append({"path": relative, "directory": False})
        # Both LAN and relay peers exchange signed path/tag/field deltas. Only publish
        # their merged projection, including metadata-only files, after installation.
        self.store._snapshot = None
        self.store.search.apply_sync(ordered + copies, changed, removed)
        self.local["metadataReady"] = True
        self.save()
        if changed and self.store.search.notify:
            try:
                self.store.search.notify()
            except Exception:
                logging.getLogger(__name__).exception("Could not refresh the window after synchronization")

    def report(self):
        entries, conflicts = self.project()
        physical = self.local["physical"]
        rows = []
        pending = 0
        metadata = self.store._metadata(self.store._internal)
        for id_, entry in sorted(entries.items(), key=lambda pair: pair[1]["path"].casefold()):
            if entry.get("deleted"):
                continue
            actual = physical.get(id_, {})
            if entry["kind"] == "link" or entry["directory"]:
                state = "metadataOnly"
            elif (entry.get("content") and actual.get("content") == entry["content"]
                  and actual["path"] == entry["path"] and self._safe_target(entry["path"]).is_file()):
                state = "available"
            else:
                state = "notDownloaded"
                pending += bool(self.selected(entry["path"], id_))
            row = {key: entry[key] for key in ("id", "name", "path", "directory", "kind", "tags", "fields")}
            row["description"] = entry.get("description", "")
            row.update(contentState=state, revision=metadata.get(id_, {}).get("revision", 0))
            row["sources"] = entry.get("sources", {})
            if id_ in self.local["evicted"] and state == "notDownloaded":
                row["evicted"] = True
            rows.append(row)
        for conflict in conflicts:
            if conflict["property"].startswith("field:"):
                for candidate in conflict["candidates"]:
                    candidate["present"], candidate["value"] = candidate["value"]
        return {"workspaceId": self.workspace_id, "entries": rows, "conflicts": conflicts,
                "contentReady": pending == 0, "metadataReady": self.local["metadataReady"], "pending": pending,
                "tombstones": {"pending": sum(bool(entry.get("deleted")) for entry in entries.values()),
                               "collected": len(self.journal.retirements)}}
