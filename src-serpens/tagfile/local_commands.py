from threading import RLock
from uuid import UUID, uuid5

from .catalog.schema import Catalog
from .catalog.tags import smart_tag
from .workspace.records import read_json


def register_local(command, require_workspace, jobs, pick_external, device_dir):
    personal = Catalog(device_dir)
    personal_lock = RLock()

    def catalog_view(catalog, directory="", store=None):
        data = catalog.read()
        data["personalGroups"] = personal.read()["groups"]
        data["locationGroups"] = []
        if store is not None:
            root = store._resolve(directory)
            path = root / ".ts" / "tsl.json"
            if path.is_file() and not path.parent.is_junction() and not path.parent.is_symlink() and not path.is_symlink():
                try:
                    data["locationGroups"] = read_json(path).get("tagGroups", [])
                except ValueError:
                    pass
        return data

    @command("jobs.get", "workspace:read", workspaceId=str, jobId=str)
    def job(*, scope, workspaceId, jobId, context):
        require_workspace(context, workspaceId)
        return jobs.get(workspaceId, jobId)

    @command("jobs.list", "workspace:read", workspaceId=str)
    def job_list(*, scope, workspaceId, context):
        require_workspace(context, workspaceId)
        return jobs.list(workspaceId)

    @command("jobs.cancel", "workspace:edit", workspaceId=str, jobId=str)
    def cancel(*, scope, workspaceId, jobId, context):
        require_workspace(context, workspaceId)
        return jobs.cancel(workspaceId, jobId)

    @command("entries.scan", "workspace:read", workspaceId=str)
    def scan(*, scope, workspaceId, context):
        store = require_workspace(context, workspaceId)
        return jobs.submit(workspaceId, "scan", store.rescan)

    @command("catalog.read", "workspace:read", workspaceId=str, directory=str)
    def catalog(*, scope, workspaceId, directory, context):
        store = require_workspace(context, workspaceId)
        return catalog_view(store.catalog, directory, store)

    @command("catalog.update", "workspace:edit", workspaceId=str, action=str, values=dict)
    def update_catalog(*, scope, workspaceId, action, values, context):
        store = require_workspace(context, workspaceId)
        with store._lock:
            catalog = store.catalog
            directory = values.get("directory", "")
            if directory:
                store._resolve(directory)
            if action == "settings":
                catalog.configure(values["mode"], values["delimiter"], values["prefix"], directory)
            elif action == "groups":
                catalog.groups(values["groups"])
            elif action == "personal":
                with personal_lock:
                    personal.groups(values["groups"])
            elif action == "collect":
                catalog.collection(values["maximum"])
            elif action == "field":
                catalog.define_field(values)
            else:
                raise ValueError("未知的标签库操作")
            return catalog_view(catalog, directory, store)

    @command("catalog.smart", "workspace:read", workspaceId=str, kind=str, value=str)
    def smart(*, scope, workspaceId, kind, value, context):
        require_workspace(context, workspaceId)
        return {"tag": smart_tag(kind, value=value)}

    @command("entries.action", "workspace:edit", workspaceId=str, action=str, entryId=str,
             path=str, operationId=str)
    def file_action(*, scope, workspaceId, action, entryId, path, operationId, context):
        store = require_workspace(context, workspaceId)
        methods = {
            "create": lambda: store.files.mkdir(path, operationId),
            "move": lambda: store.files.move(entryId, path, operationId),
            "copy": lambda: jobs.submit(workspaceId, "copy", lambda progress: store.files._move(
                "copy", entryId, path, operationId, progress=progress,
            )),
            "recycle": lambda: store.files.recycle(entryId, operationId),
            "restore": lambda: store.files.restore(entryId, operationId),
        }
        return methods[action]()

    @command("entries.trash", "workspace:read", workspaceId=str)
    def trash(*, scope, workspaceId, context):
        return require_workspace(context, workspaceId).files.trash()

    @command("links.choose", "workspace:edit", workspaceId=str, directory=str, kind=str, entryId=str,
             operationId=str)
    def choose_link(*, scope, workspaceId, directory, kind, entryId, operationId, context):
        store = require_workspace(context, workspaceId)
        if kind not in {"file", "directory"}:
            raise ValueError("请选择文件或目录")
        path = pick_external(kind, context)
        if path is None:
            return None
        require_workspace(context, workspaceId)
        return store.links.bind(entryId, path) if entryId else store.links.add(path, directory, operationId)

    @command("links.materialize", "workspace:edit", workspaceId=str, entryId=str,
             path=str, operationId=str)
    def materialize(*, scope, workspaceId, entryId, path, operationId, context):
        store = require_workspace(context, workspaceId)
        return jobs.submit(workspaceId, "materialize", lambda progress: store.links.materialize(
            entryId, path, operationId, progress=progress,
        ))

    @command("entries.bulk", "workspace:edit", workspaceId=str, items=list, changes=dict, operationId=str)
    def bulk(*, scope, workspaceId, items, changes, operationId, context):
        store = require_workspace(context, workspaceId)
        if len(items) > 256:
            raise ValueError("一次最多处理 256 个条目")
        result = []
        for item in items:
            context.check_cancelled()
            identity = item["id"]
            operation = str(uuid5(UUID(operationId), identity))
            try:
                if "tag" in changes:
                    row = store.tag(identity, changes["tag"], operation, item["revision"], remove=bool(changes.get("remove")))
                elif "tags" in changes:
                    row = store.tags(identity, changes["tags"], operation, item["revision"], remove=bool(changes.get("remove")))
                elif "clear" in changes:
                    row = store._commit(identity, operation, item["revision"], {"clear": True})
                elif "undo" in changes:
                    row = store.undo(identity, changes["undo"], operation, item["revision"])
                else:
                    row = store.field(identity, changes["field"], changes["value"], operation, item["revision"])
                result.append({"id": identity, "entry": row, "operationId": operation})
            except (OSError, ValueError, KeyError, StopIteration) as exc:
                result.append({"id": identity, "error": str(exc) or "未找到变更"})
        return result
