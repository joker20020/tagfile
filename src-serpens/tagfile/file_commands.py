"""File browsing, search, preview and metadata commands for the current document."""

from .preview import describe_preview, read_preview_chunk, thumbnail
from .workspace.index_rules import DEVELOPMENT_DIRS, IndexRules, SYSTEM_DIRS


def register_files(command, *, registry, device_dir, watcher, view_lock, require_workspace,
                   permits_workspace, synchronization, analysis, jobs):
    def attach_index(store, context):
        if not context.app:
            return
        workspaceId = store.workspace_id
        def notify():
            if not store._released:
                context.app.emit("workspace.changed", {"scope": "active", "workspaceId": workspaceId})

        def changed():
            try:
                if store._released or not registry.get(workspaceId).available:
                    return
            except KeyError:
                return
            notify()
            try:
                service = analysis()
                for rule in service.rules(workspaceId):
                    if rule["background"]:
                        service.analyze(workspaceId, [], directory_id=rule["directoryId"], background=True)
            except (ImportError, OSError, RuntimeError, KeyError, ValueError):
                pass

        try:
            watcher.watch(workspaceId, store.root, changed, refresh=store.search.refresh, ignore=device_dir)
        except OSError:
            pass  # Explicit rescan remains available on unsupported volumes.
        store.search.start(notify, virtual_entries)

    def virtual_entries(workspace_id):
        if not (device_dir / "sync" / "spaces" / workspace_id / "membership.json").is_file():
            return ()
        return [item for item in synchronization().status(workspace_id)["entries"]
                if item["contentState"] == "notDownloaded"]

    @command("workspace.indexRules", "workspace:read", workspaceId=str)
    def index_rules(*, scope, workspaceId, context):
        context.check_cancelled()
        rules = registry.store(workspaceId).search.rules
        return {"rules": rules.data, "defaults": list(SYSTEM_DIRS), "development": list(DEVELOPMENT_DIRS)}

    @command("workspace.setIndexRules", "workspace:edit", workspaceId=str, rules=dict)
    def set_rules(*, scope, workspaceId, rules, context):
        validated = IndexRules(rules)
        with view_lock:
            context.check_cancelled()
            return registry.store(workspaceId).search.queue_rebuild(jobs, virtual_entries, validated)

    @command("workspace.rebuildIndex", "workspace:edit", workspaceId=str)
    def rebuild_index(*, scope, workspaceId, context):
        # Management commands can target any registered volume without activating a pane.
        with view_lock:
            context.check_cancelled()
            return registry.store(workspaceId).search.queue_rebuild(jobs, virtual_entries)

    @command("workspace.compactIndex", "workspace:edit", workspaceId=str)
    def compact_index(*, scope, workspaceId, context):
        with view_lock:
            context.check_cancelled()
            return registry.store(workspaceId).search.queue_compact(jobs)

    @command("entries.scan", "workspace:read", workspaceId=str)
    def scan(*, scope, workspaceId, context):
        store = require_workspace(context, workspaceId)
        return store.search.queue_rebuild(jobs, virtual_entries)

    @command("catalog.directoryTags", "workspace:read", workspaceId=str, directory=str, recursive=bool)
    def directory_tags(*, scope, workspaceId, directory, recursive, context):
        store = require_workspace(context, workspaceId)
        store._resolve(directory)
        attach_index(store, context)
        tags = store.search.directory_tags(directory, recursive)
        context.check_cancelled()
        return {"tags": tags, "indexing": store.search.indexing or store.search.rebuilding,
                "failed": store.search.failed}

    @command("entries.listDirect", "workspace:read", workspaceId=str, directory=str, offset=int, limit=int, query=str)
    def direct_entries(**params):
        return entries(**params, direct=True)

    @command("entries.list", "workspace:read", workspaceId=str, directory=str, offset=int, limit=int, query=str)
    def entries(*, scope, workspaceId, directory, offset, limit, query, context, direct=False):
        with view_lock:
            store = require_workspace(context, workspaceId)
        attach_index(store, context)
        page = store.list_entries(directory, offset, limit, query, virtual=virtual_entries(workspaceId),
                                  direct=direct, check_cancelled=context.check_cancelled)
        context.check_cancelled()
        with view_lock:
            if permits_workspace(context, workspaceId) and not query:
                registry.remember(workspaceId, directory)
        return page

    @command("entries.searchSpaces", "workspace:read", workspaceIds=list, query=str, offset=int, limit=int)
    def search_spaces(*, scope, workspaceIds, query, offset, limit, context):
        if not query.strip() or not 1 <= limit <= 256 or offset < 0 or len(workspaceIds) > 32:
            raise ValueError("请输入搜索内容并选择工作空间")
        rows, total = [], 0
        indexing = failed = False
        for workspace_id in dict.fromkeys(workspaceIds):
            context.check_cancelled()
            workspace = registry.get(workspace_id)
            if not workspace.available:
                continue
            store = registry.store(workspace_id)
            attach_index(store, context)
            virtual = virtual_entries(workspace_id)
            next_page = 0
            while next_page is not None and next_page < offset + limit:
                context.check_cancelled()
                result = store.list_entries("", next_page, min(256, offset + limit - next_page), query,
                                            virtual=virtual, check_cancelled=context.check_cancelled)
                indexing |= result["indexing"]
                failed |= result["indexFailed"]
                if next_page == 0:
                    total += result["total"]
                rows.extend({**entry, "workspaceId": workspace.id, "workspaceName": workspace.root.name or str(workspace.root)}
                            for entry in result["entries"])
                next_page = result["nextOffset"]
        rows.sort(key=lambda row: (not row["directory"], row["path"].casefold(), row["path"], row["workspaceId"]))
        return {"entries": rows[offset:offset + limit], "total": total, "indexing": indexing, "indexFailed": failed,
                "nextOffset": offset + limit if offset + limit < total else None}

    @command("entries.preview", "workspace:read", workspaceId=str, entryId=str)
    def preview(*, scope, workspaceId, entryId, context):
        with view_lock:
            return {"text": require_workspace(context, workspaceId).preview(entryId)}

    @command("files.thumbnail", "workspace:read", workspaceId=str, entryId=str)
    def file_thumbnail(*, scope, workspaceId, entryId, context):
        with view_lock:
            path = require_workspace(context, workspaceId).entry_path(entryId)
        context.check_cancelled()
        return thumbnail(path)

    @command("files.preview", "workspace:read", workspaceId=str, entryId=str, path=str)
    def file_preview(*, scope, workspaceId, entryId, path, context):
        with view_lock:
            store = require_workspace(context, workspaceId)
            return describe_preview(store.preview_path(entryId, path))

    @command("files.previewChunk", "workspace:read", workspaceId=str, entryId=str, path=str, version=str, offset=int)
    def file_preview_chunk(*, scope, workspaceId, entryId, path, version, offset, context):
        with view_lock:
            store = require_workspace(context, workspaceId)
            return read_preview_chunk(store.preview_path(entryId, path), version, offset)

    @command("entries.open", "workspace:open", workspaceId=str, entryId=str)
    def open_entry(*, scope, workspaceId, entryId, context):
        with view_lock:
            require_workspace(context, workspaceId).open_entry(entryId)
        return {"opened": True}

    @command("tags.apply", "workspace:edit", workspaceId=str, entryId=str,
             tag=str, remove=bool, operationId=str, expectedRevision=int)
    def tag(*, scope, workspaceId, entryId, tag, remove, operationId, expectedRevision, context):
        with view_lock:
            return require_workspace(context, workspaceId).tag(entryId, tag, operationId, expectedRevision, remove=remove)

    @command("fields.set", "workspace:edit", workspaceId=str, entryId=str,
             name=str, value=str, operationId=str, expectedRevision=int)
    def set_field(*, scope, workspaceId, entryId, name, value, operationId, expectedRevision, context):
        with view_lock:
            return require_workspace(context, workspaceId).field(entryId, name, value, operationId, expectedRevision)
