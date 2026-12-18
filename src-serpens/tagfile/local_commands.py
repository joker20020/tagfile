from threading import RLock
from uuid import UUID, uuid5

from .catalog.schema import Catalog
from .catalog.tags import smart_tag
from .workspace.records import read_json
from .workspace.transfer import transfer_entry


def register_local(command, require_workspace, jobs, pick_external, device_dir, require_workspaces):
    personal = Catalog(device_dir)
    personal_lock = RLock()

    def catalog_view(catalog, directory="", store=None):
        data = catalog.read()
        data["personalGroups"] = personal.read()["groups"]
        data["locationGroups"] = []
        if store is not None:
            # Older workspaces may have native tags but no library yet. Keep reads side-effect free.
            if "collectMax" not in data:
                catalog.include_existing(data, store.listing_snapshot().metadata)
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

    @command("jobs.delete", "workspace:edit", workspaceId=str, jobId=str)
    def delete_job(*, scope, workspaceId, jobId, context):
        require_workspace(context, workspaceId)
        return jobs.delete(workspaceId, jobId)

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
                catalog.collection(values["maximum"], metadata=store.listing_snapshot().metadata)
            elif action == "tagPreferences":
                catalog.tag_preferences(values["defaultColor"], values["defaultTextColor"], values["dragOrder"])
            elif action == "field":
                catalog.define_field(values)
            else:
                raise ValueError("未知的标签库操作")
            return catalog_view(catalog, directory, store)

    @command("catalog.fieldPreview", "workspace:read", workspaceId=str, definition=dict)
    def field_preview(*, scope, workspaceId, definition, context):
        store = require_workspace(context, workspaceId)
        return store.catalog.preview_field_change(store, definition)

    @command("catalog.fieldConfirm", "workspace:edit", workspaceId=str, definition=dict, token=str)
    def field_confirm(*, scope, workspaceId, definition, token, context):
        store = require_workspace(context, workspaceId)
        with store._lock:
            catalog = store.catalog
            catalog.confirm_field_change(store, definition, token)
            return catalog_view(catalog)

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
            "purge": lambda: store.files.purge(entryId, operationId),
        }
        return methods[action]()

    @command("entries.trash", "workspace:read", workspaceId=str)
    def trash(*, scope, workspaceId, context):
        return require_workspace(context, workspaceId).files.trash()

    @command("entries.transfer", "workspace:edit", workspaceId=str, destinationWorkspaceId=str,
             entryId=str, directory=str, action=str, operationId=str)
    def transfer(*, scope, workspaceId, destinationWorkspaceId, entryId, directory, action, operationId, context):
        if action not in {"copy", "move"} or workspaceId == destinationWorkspaceId:
            raise ValueError("请选择另一个工作空间及复制或移动操作")
        operation = str(UUID(operationId))
        source, destination = require_workspaces(context, workspaceId, destinationWorkspaceId)

        def notify(job):
            if context.app and job["status"] == "completed":
                for identity in (workspaceId, destinationWorkspaceId):
                    context.app.emit("workspace.changed", {"scope": "active", "workspaceId": identity})

        return jobs.submit(destinationWorkspaceId, action, lambda progress: transfer_entry(
            source, destination, entryId, directory, action, operation, progress,
        ), notify=notify)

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

    @command("links.browse", "workspace:read", workspaceId=str, entryId=str, path=str, offset=int, limit=int)
    def browse_link(*, scope, workspaceId, entryId, path, offset, limit, context):
        return require_workspace(context, workspaceId).links.browse(entryId, path, offset=offset, limit=limit)

    @command("links.previewChild", "workspace:read", workspaceId=str, entryId=str, path=str)
    def preview_link(*, scope, workspaceId, entryId, path, context):
        return {"text": require_workspace(context, workspaceId).links.preview(entryId, path)}

    @command("links.openChild", "workspace:open", workspaceId=str, entryId=str, path=str)
    def open_external_child(*, scope, workspaceId, entryId, path, context):
        require_workspace(context, workspaceId).links.open_child(entryId, path)
        return {"opened": True}

    @command("links.addChild", "workspace:edit", workspaceId=str, entryId=str, path=str,
             directory=str, operationId=str)
    def link_child(*, scope, workspaceId, entryId, path, directory, operationId, context):
        return require_workspace(context, workspaceId).links.add_child(entryId, path, directory, operationId)

    @command("links.planMigration", "workspace:read", workspaceId=str, entryId=str, path=str)
    def plan_migration(*, scope, workspaceId, entryId, path, context):
        return require_workspace(context, workspaceId).links.plan_migration(entryId, path)

    @command("links.original", "workspace:edit", workspaceId=str, entryId=str, action=str)
    def link_original(*, scope, workspaceId, entryId, action, context):
        links = require_workspace(context, workspaceId).links
        if action == "status":
            # The absence of an external original is expected for ordinary files.
            return {"original": links.original(entryId)}
        return {"move": links.move_original, "restore": links.restore_original}[action](entryId)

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
