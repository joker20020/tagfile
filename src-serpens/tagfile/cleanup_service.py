"""Device-local cleanup schedules and one-use, workspace-bound scan previews."""

import logging
from threading import RLock, Timer
from time import time
from uuid import UUID, uuid4

from .workspace import cleanup, cleanup_rules
from .workspace.records import read_json, write_json


class CleanupService:
    def __init__(self, registry, jobs):
        self.registry = registry
        self.jobs = jobs
        self.directory = registry.path.parent / "cleanup"
        self.lock = RLock()
        self.running = {}
        self.previews = {}
        self.timer = None

    def _path(self, key):
        return self.directory / f"{UUID(key)}.json"

    @staticmethod
    def _binding(workspace):
        return {"root": str(workspace.root), "identity": list(workspace.identity or ())}

    def _read(self, workspace):
        path = self._path(workspace.id)
        if path.is_file():
            doc = read_json(path)
            if doc["binding"] == self._binding(workspace):
                return doc
        return {"binding": self._binding(workspace), "plan": {"mode": "off", "hours": 24, "rules": []},
                "next": None, "last": None}

    def save(self, key, plan, confirmed):
        with self.lock:
            if key in self.running:
                raise ValueError("清理任务正在运行")
            workspace = self.registry.get(key)
            checked = cleanup.validate(self.registry.store(key), plan)
            if (checked["mode"] == "clean" or any(r["permanent"] for r in checked["rules"])) and confirmed is not True:
                raise PermissionError("请确认自动清理或永久删除规则")
            doc = self._read(workspace)
            due = time() + checked["hours"] * 3600 if checked["mode"] != "off" else None
            write_json(self._path(key), {**doc, "plan": checked, "next": due})
            self.previews.pop(key, None)
            if due:
                self.start()

    def forget(self, key):
        with self.lock:
            self.cancel(key)
            self.previews.pop(key, None)
            self._path(key).unlink(missing_ok=True)

    def cancel(self, key):
        with self.lock:
            if key in self.running:
                self.jobs.cancel(key, self.running[key])

    def summary(self, key):
        with self.lock:
            try:
                doc = self._read(self.registry.get(key))
                return {"mode": doc["plan"]["mode"], "next": doc["next"], "active": key in self.running}
            except (KeyError, OSError, ValueError, TypeError):
                return None

    def view(self, key):
        with self.lock:
            workspace = self.registry.get(key)
            doc = self._read(workspace)
            last = self.running.get(key) or doc["last"]
            job = self.jobs.get(key, last) if last else None
            preview = self.previews.get(key)
            rows = []
            if preview and (preview["binding"] != self._binding(workspace) or preview["expires"] < time()):
                self.previews.pop(key)
                preview = None
            if preview:
                rows = [{"path": row["path"], "size": row["identity"][2], "modified": row["identity"][3] // 1_000_000,
                         "name": row["rule"]["name"], "permanent": row["rule"]["permanent"]}
                        for row in preview["items"]]
            return {"plan": doc["plan"], "next": doc["next"], "job": job, "limit": cleanup.BATCH_LIMIT,
                    "locations": cleanup.locations(self.registry.store(key)),
                    "token": preview["token"] if preview else None, "items": rows}

    def submit(self, key, *, selection=None, scheduled=False):
        with self.lock:
            if key in self.running:
                raise ValueError("已有清理任务")
            workspace = self.registry.get(key)
            doc = self._read(workspace)
            plan = doc["plan"]
            if scheduled and (not doc["next"] or doc["next"] > time() or plan["mode"] == "off"):
                return
            store = self.registry.store(key)
            if not any(rule["enabled"] for rule in plan["rules"]):
                raise ValueError("没有启用的规则")
            items = None
            if selection is not None:
                preview = self.previews.get(key)
                indexes = selection.get("indexes")
                if (not preview or preview["token"] != selection.get("token") or preview["expires"] < time()
                        or preview["binding"] != doc["binding"] or preview["plan"] != plan
                        or not isinstance(indexes, list) or not indexes or len(indexes) > cleanup.BATCH_LIMIT
                        or any(type(i) is not int or not 0 <= i < len(preview["items"]) for i in indexes)):
                    raise ValueError("预览已失效，请重新扫描")
                items = [preview["items"][i] for i in dict.fromkeys(indexes)]
                if selection.get("confirmed") is not True:
                    raise PermissionError("请确认清理")

            def work(progress):
                if items is not None:
                    return cleanup.apply(store, items, progress)
                checked = cleanup.validate(store, plan, saving=False)
                reports = []
                found, skipped = cleanup.scan(store, checked, progress, reports=reports)
                result = {"matched": len(found), "bytes": sum(item["identity"][2] for item in found),
                          "scanSkipped": skipped, "limited": len(found) == cleanup.BATCH_LIMIT,
                          "reports": reports}
                progress(len(found), len(found))
                if scheduled and checked["mode"] == "clean":
                    return {**result, **cleanup.apply(store, found, progress)}
                with self.lock:
                    if found and not store._released:
                        self.previews[key] = {"token": str(uuid4()), "expires": time() + 1800,
                                              "binding": doc["binding"], "plan": plan, "items": found}
                return result

            def track(job):
                if job["status"] not in {"completed", "failed", "cancelled"}:
                    return
                with self.lock:
                    self.running.pop(key, None)
                if store.search.notify and not store._released:
                    try:
                        store.search.notify()
                    except Exception:
                        logging.getLogger(__name__).exception("Cleanup notification failed")

            # Advance the timer before executing, so a restart cannot immediately repeat a batch.
            if scheduled:
                doc["next"] = time() + plan["hours"] * 3600
                write_json(self._path(key), doc)
            self.previews.pop(key, None)
            kind = "cleanup" if selection is not None or scheduled and plan["mode"] == "clean" else "cleanup.scan"
            job = self.jobs.submit(key, kind, work, notify=track)
            self.running[key] = job["id"]
            write_json(self._path(key), {**doc, "last": job["id"]})
            return job

    def tick(self):
        for space in self.registry.list():
            try:
                with self.lock:
                    if space.id in self.running or not self._path(space.id).is_file():
                        continue
                    doc = self._read(space)
                    if doc["next"] and doc["next"] <= time() and space.available:
                        self.submit(space.id, scheduled=True)
            except (OSError, ValueError, RuntimeError, KeyError, TypeError):
                logging.getLogger(__name__).exception("Could not schedule cleanup for %s", space.id)

    def start(self):
        with self.lock:
            if self.timer is not None or not self.directory.is_dir():
                return

            def check():
                try:
                    self.tick()
                finally:
                    with self.lock:
                        self.timer = None
                        self.start()

            self.timer = Timer(60, check)
            self.timer.daemon = True
            self.timer.start()


def register_cleanup(command, registry, jobs):
    service = CleanupService(registry, jobs)

    @command("workspace.cleanupRules", "workspace:read", workspaceId=str, action=str, values=dict)
    def rule_library(*, scope, workspaceId, action, values, context):
        context.check_cancelled()
        store = registry.store(workspaceId)
        try:
            if action == "export":
                return {"text": cleanup_rules.export(values["rules"])}
            if action == "library":
                rules = [rule for rule in cleanup_rules.builtins().values() if cleanup_rules.applies(rule)]
            elif action == "validate":
                rules = cleanup_rules.parse(values["text"])
            else:
                raise ValueError("Unknown rule operation")
            result = []
            for rule in rules:
                context.check_cancelled()
                try:
                    directories = list(dict.fromkeys(item["directory"] for item in cleanup.expand(store, rule)))
                except ValueError as error:
                    if action != "library":
                        raise ValueError(f"{rule['id']} · {error}") from error
                    result.append({"rule": rule, "directories": [], "supported": True, "error": str(error)})
                    continue
                supported = cleanup_rules.applies(rule) and any(cleanup_rules.applies(t) for t in rule["targets"])
                result.append({"rule": rule, "directories": directories, "supported": supported})
            return {"entries": result}
        except (KeyError, ValueError, TypeError) as error:
            return {"error": str(error)[:400]}

    @command("workspace.cleanup", "workspace:edit", workspaceId=str, action=str, values=dict)
    def cleanup_action(*, scope, workspaceId, action, values, context):
        context.check_cancelled()
        registry.get(workspaceId)
        if action == "save":
            service.save(workspaceId, values["plan"], values.get("confirmed"))
        elif action == "scan":
            service.submit(workspaceId)
        elif action == "apply":
            service.submit(workspaceId, selection=values)
        elif action == "cancel":
            service.cancel(workspaceId)
        elif action != "get":
            raise ValueError("清理操作无效")
        return service.view(workspaceId)

    service.start()
    return service
