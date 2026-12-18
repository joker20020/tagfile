from threading import RLock
from weakref import WeakKeyDictionary

from serpens import App

from .cleanup_service import register_cleanup
from .desktop_settings import register_tray_settings
from .file_commands import register_files
from .integrations import register_integrations
from .jobs import Jobs
from .local_commands import register_local
from .platform.picker import create_picker
from .update_settings import register_update_settings
from .workspace.registry import WorkspaceRegistry, default_device_dir
from .workspace.watch import WorkspaceWatch


def create_app(*, pick_folder=None, device_dir=None) -> App:
    app = App()
    pick_external = create_picker(pick_folder)
    view_lock = RLock()
    device_dir = device_dir or default_device_dir()
    register_tray_settings(app, device_dir)
    register_update_settings(app)
    registry = WorkspaceRegistry(device_dir)
    jobs = Jobs(device_dir)
    watcher = WorkspaceWatch()
    app.event("workspace.changed", permission="workspace:read", scope="scope")
    views = WeakKeyDictionary()
    pane_views = WeakKeyDictionary()
    sync_views = WeakKeyDictionary()
    local_sync = None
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

    def command(command_name, permission, **params):
        return app.command(command_name, permission=permission, scope="scope",
                           params={"scope": str, **params}, with_context=True)

    cleanup = register_cleanup(command, registry, jobs)

    def selected_sync(context):
        return local_sync if context.window is None else sync_views.get(context.window)

    def set_sync(context, identity):
        nonlocal local_sync
        if context.window is None:
            local_sync = identity
        else:
            sync_views[context.window] = identity

    @command("sync.select", "workspace:edit", workspaceId=str)
    def select_sync(*, scope, workspaceId, context):
        with view_lock:
            context.check_cancelled()
            registry.store(workspaceId)
            set_sync(context, workspaceId)
            return registry.get(workspaceId).view()

    def require_sync(context, workspace_id):
        with view_lock:
            context.check_cancelled()
            selected = selected_sync(context)
            if selected is None:
                return require_workspace(context, workspace_id)
            if selected != workspace_id:
                raise PermissionError("同步空间已经切换。")
            return registry.store(workspace_id)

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

    @command("workspace.indexes", "workspace:read")
    def indexes(*, scope, context):
        context.check_cancelled()
        return [{**row, "cleanup": cleanup.summary(row["workspaceId"])} for row in registry.index_statuses()]

    @app.command(
        "workspace.chooseExclusion", permission="workspace:choose", scope="action",
        params={"action": str, "workspaceId": str}, with_context=True,
    )
    def choose_exclusion(*, action, workspaceId, context):
        workspace = registry.get(workspaceId)
        selected = pick_external("directory", context)
        if selected is None:
            return None
        context.check_cancelled()
        path = selected.resolve(strict=True)
        if not workspace.available or not path.is_dir() or path == workspace.root or not path.is_relative_to(workspace.root):
            raise ValueError("请选择此工作空间中的子目录")
        return path.relative_to(workspace.root).as_posix()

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

    @command("workspace.closePane", "workspace:read", workspaceId=str, side=str)
    def close_pane(*, scope, workspaceId, side, context):
        validate_side(side)
        with view_lock:
            context.check_cancelled()
            slots = dict(panes(context) or {})
            if slots.get(side) != workspaceId:
                raise PermissionError("此窗口的工作空间已经切换。")
            del slots[side]
            set_panes(context, slots)
            if current(context) == workspaceId:
                set_current(context, next(iter(slots.values()), None))
            return {"closed": workspaceId}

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
            registry.get(workspaceId)
            cleanup.forget(workspaceId)
            registry.forget(workspaceId)
            if selected_sync(context) == workspaceId:
                set_sync(context, "")
            release_workspace(workspaceId)
            availability.pop(workspaceId, None)
            if slots is not None:
                slots = {side: identity for side, identity in slots.items() if identity != workspaceId}
                set_panes(context, slots)
            if current(context) == workspaceId:
                set_current(context, next(iter((slots or {}).values()), None))
            return {"removed": workspaceId}

    register_local(command, require_workspace, jobs, pick_external, device_dir, require_workspaces)
    synchronization, analysis = register_integrations(
        command, registry, jobs, device_dir, require_workspace, pick_external, open_workspace, require_sync,
    )
    register_files(
        command, registry=registry, device_dir=device_dir, watcher=watcher, view_lock=view_lock,
        require_workspace=require_workspace, permits_workspace=permits_workspace,
        synchronization=synchronization, analysis=analysis, jobs=jobs,
    )
    return app
