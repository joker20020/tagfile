import sys
from threading import Lock, RLock
from weakref import WeakKeyDictionary

from serpens import App

from .desktop_settings import register_tray_settings
from .integrations import register_integrations
from .jobs import Jobs
from .local_commands import register_local
from .preview import describe_preview, read_preview_chunk
from .workspace.registry import WorkspaceRegistry, default_device_dir
from .workspace.watch import WorkspaceWatch


def create_desktop_app() -> App:
    return create_app(apply_native_settings=True)


def create_app(*, pick_folder=None, device_dir=None, apply_native_settings=False) -> App:
    app = App()
    dialog_lock = Lock()
    view_lock = RLock()
    device_dir = device_dir or default_device_dir()
    register_tray_settings(app, device_dir, apply_at_startup=apply_native_settings)
    registry = WorkspaceRegistry(device_dir)
    jobs = Jobs(device_dir)
    watcher = WorkspaceWatch()
    app.event("workspace.changed", permission="workspace:read", scope="scope")
    views = WeakKeyDictionary()
    pane_views = WeakKeyDictionary()
    local_view = None
    local_panes = None
    availability = {}

    def current(context):
        if context.window is None:
            return local_view
        return views.get(context.window)

    def set_current(context, workspace_id):
        nonlocal local_view
        if context.window is None:
            local_view = workspace_id
        else:
            views[context.window] = workspace_id

    def panes(context):
        return local_panes if context.window is None else pane_views.get(context.window)

    def set_panes(context, slots):
        nonlocal local_panes
        if context.window is None:
            local_panes = slots
        elif slots is None:
            pane_views.pop(context.window, None)
        else:
            pane_views[context.window] = slots

    def validate_side(side):
        if side not in {"left", "right"}:
            raise ValueError("请选择左窗格或右窗格。")

    def assign_pane(context, side, workspace_id):
        set_panes(context, {**(panes(context) or {}), side: workspace_id})
        set_current(context, workspace_id)

    def permits_workspace(context, workspace_id):
        slots = panes(context)
        return workspace_id in slots.values() if slots is not None else current(context) == workspace_id

    def require_workspaces(context, *workspace_ids):
        with view_lock:
            context.check_cancelled()
            if not all(permits_workspace(context, workspace_id) for workspace_id in workspace_ids):
                raise PermissionError("此窗口的工作空间已经切换。")
            return tuple(registry.store(workspace_id) for workspace_id in workspace_ids)

    def require_workspace(context, workspace_id):
        return require_workspaces(context, workspace_id)[0]

    def pick_external(kind, context):
        if not dialog_lock.acquire(blocking=False):
            raise RuntimeError("已有一个文件选择器打开")
        try:
            context.check_cancelled()
            if kind == "directory" and pick_folder:
                selected = pick_folder()
            elif sys.platform == "win32":
                from .platform.windows import choose_file, choose_folder

                selected = (choose_folder if kind == "directory" else choose_file)()
            else:
                from .platform.linux import choose_file, choose_folder

                selected = (choose_folder if kind == "directory" else choose_file)(check_cancelled=context.check_cancelled)
            context.check_cancelled()
            return selected
        finally:
            dialog_lock.release()

    def command(command_name, permission, **params):
        return app.command(command_name, permission=permission, scope="scope",
                           params={"scope": str, **params}, with_context=True)

    def release_workspace(workspace_id):
        jobs.cancel_workspace(workspace_id)
        watcher.forget(workspace_id)
        registry.release_store(workspace_id)

    def open_workspace(folder, context, *, rejoin_workspace=None, legacy=False):
        with view_lock:
            context.check_cancelled()
            known = {workspace.id: workspace for workspace in registry.list()}
            if rejoin_workspace is not None:
                release_workspace(rejoin_workspace)
            workspace = registry.open(folder, rejoin_workspace=rejoin_workspace)
            previous = known.get(workspace.id)
            if rejoin_workspace is None and previous is not None and previous != workspace:
                release_workspace(workspace.id)
            if legacy:
                set_panes(context, None)
            if panes(context) is None:
                set_current(context, workspace.id)
            return workspace.view()

    @command("workspace.list", "workspace:read")
    def list_workspaces(*, scope, context):
        with view_lock:
            slots = panes(context)
            active = current(context)
            if slots is None:
                active = active or registry.active_id
            set_current(context, active)
            workspaces = [workspace.view() for workspace in registry.list()]
            for workspace in workspaces:
                identity = workspace["id"]
                online = workspace["available"]
                if not online and availability.get(identity) is not False:
                    release_workspace(identity)
                availability[identity] = online
            return {"workspaces": workspaces, "active": active, "panes": dict(slots or {})}

    @app.command(
        "workspace.choose", permission="workspace:choose", scope="action",
        params={"action": str}, with_context=True,
    )
    def choose(*, action, context):
        folder = pick_external("directory", context)
        if folder is None:
            return None
        return open_workspace(folder, context, legacy=True)

    @app.command(
        "workspace.choosePane", permission="workspace:choose", scope="action",
        params={"action": str, "side": str}, with_context=True,
    )
    def choose_pane(*, action, side, context):
        validate_side(side)
        folder = pick_external("directory", context)
        if folder is None:
            return None
        with view_lock:
            workspace = open_workspace(folder, context)
            assign_pane(context, side, workspace["id"])
            return workspace

    @app.command(
        "workspace.locate", permission="workspace:choose", scope="action",
        params={"action": str, "workspaceId": str}, with_context=True,
    )
    def locate(*, action, workspaceId, context):
        registry.get(workspaceId)
        folder = pick_external("directory", context)
        if folder is None:
            return None
        with view_lock:
            context.check_cancelled()
            previous = registry.get(workspaceId)
            workspace = registry.locate(workspaceId, folder)
            if previous != workspace or availability.get(workspaceId) is False:
                release_workspace(workspaceId)
            result = workspace.view()
            availability[workspaceId] = result["available"]
            return result

    @command("workspace.openPane", "workspace:read", workspaceId=str, side=str)
    def open_pane(*, scope, workspaceId, side, context):
        validate_side(side)
        with view_lock:
            context.check_cancelled()
            workspace = registry.activate(workspaceId, allow_offline=True)
            assign_pane(context, side, workspace.id)
            return workspace.view()

    @command("workspace.activate", "workspace:read", workspaceId=str)
    def activate(*, scope, workspaceId, context):
        with view_lock:
            workspace = registry.activate(workspaceId)
            set_panes(context, None)
            set_current(context, workspace.id)
            return workspace.view()

    @command("workspace.forget", "workspace:read", workspaceId=str)
    def forget(*, scope, workspaceId, context):
        with view_lock:
            slots = panes(context)
            context.check_cancelled()
            registry.forget(workspaceId)
            release_workspace(workspaceId)
            availability.pop(workspaceId, None)
            if slots is not None:
                slots = {side: identity for side, identity in slots.items() if identity != workspaceId}
                set_panes(context, slots)
            if current(context) == workspaceId:
                set_current(context, next(iter((slots or {}).values()), None))
            return {"removed": workspaceId}

    @command("entries.list", "workspace:read", workspaceId=str, directory=str, offset=int, limit=int, query=str)
    def entries(*, scope, workspaceId, directory, offset, limit, query, context):
        with view_lock:
            store = require_workspace(context, workspaceId)
        if context.app and store.root.is_dir():
            def changed():
                try:
                    if not registry.get(workspaceId).available:
                        return
                except KeyError:
                    return
                context.app.emit("workspace.changed", {"scope": "active", "workspaceId": workspaceId})
                try:
                    service = analysis()
                    for rule in service.rules(workspaceId):
                        if rule["background"]:
                            service.analyze(workspaceId, [], directory_id=rule["directoryId"], background=True)
                except (ImportError, OSError, RuntimeError, KeyError, ValueError):
                    pass

            try:
                watcher.watch(workspaceId, store.root, changed)
            except OSError:
                pass  # Explicit refresh is available on unsupported volumes.
        virtual = ()
        if (device_dir / "sync" / "spaces" / workspaceId / "membership.json").is_file():
            virtual = [item for item in synchronization().status(workspaceId)["entries"]
                       if item["contentState"] == "notDownloaded"]
        page = store.list_entries(directory, offset, limit, query, virtual=virtual)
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
        for workspace_id in dict.fromkeys(workspaceIds):
            context.check_cancelled()
            workspace = registry.get(workspace_id)
            if not workspace.available:
                continue
            store = registry.store(workspace_id)
            next_page = 0
            while next_page is not None and next_page < offset + limit:
                context.check_cancelled()
                result = store.list_entries("", next_page, min(256, offset + limit - next_page), query)
                if next_page == 0:
                    total += result["total"]
                rows.extend({**entry, "workspaceId": workspace.id, "workspaceName": workspace.root.name}
                            for entry in result["entries"])
                next_page = result["nextOffset"]
        rows.sort(key=lambda row: (not row["directory"], row["path"].casefold(), row["path"], row["workspaceId"]))
        return {"entries": rows[offset:offset + limit], "total": total,
                "nextOffset": offset + limit if offset + limit < total else None}

    @command("entries.preview", "workspace:read", workspaceId=str, entryId=str)
    def preview(*, scope, workspaceId, entryId, context):
        with view_lock:
            return {"text": require_workspace(context, workspaceId).preview(entryId)}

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

    register_local(command, require_workspace, jobs, pick_external, device_dir, require_workspaces)
    synchronization, analysis = register_integrations(
        command, registry, jobs, device_dir, require_workspace, pick_external, open_workspace,
    )
    return app
