from threading import Lock, RLock
from weakref import WeakKeyDictionary

from serpens import App

from .platform.windows import choose_folder
from .workspace.registry import WorkspaceRegistry, default_device_dir


def create_app(*, pick_folder=choose_folder, device_dir=None) -> App:
    app = App()
    dialog_lock = Lock()
    view_lock = RLock()
    registry = WorkspaceRegistry(device_dir or default_device_dir())
    views = WeakKeyDictionary()
    local_view = None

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

    def require_workspace(context, workspace_id):
        context.check_cancelled()
        if current(context) != workspace_id:
            raise PermissionError("此窗口的工作空间已经切换。")
        return registry.store(workspace_id)

    def command(command_name, permission, **params):
        return app.command(command_name, permission=permission, scope="scope",
                           params={"scope": str, **params}, with_context=True)

    @command("workspace.list", "workspace:read")
    def list_workspaces(*, scope, context):
        with view_lock:
            active = current(context) or registry.active_id
            set_current(context, active)
            return {"workspaces": [workspace.view() for workspace in registry.list()], "active": active}

    @app.command(
        "workspace.choose", permission="workspace:choose", scope="action",
        params={"action": str}, with_context=True,
    )
    def choose(*, action, context):
        if not dialog_lock.acquire(blocking=False):
            raise RuntimeError("A folder dialog is already open")
        try:
            context.check_cancelled()
            folder = pick_folder()
            context.check_cancelled()
            if folder is None:
                return None
            with view_lock:
                workspace = registry.open(folder)
                set_current(context, workspace.id)
                return workspace.view()
        finally:
            dialog_lock.release()

    @command("workspace.activate", "workspace:read", workspaceId=str)
    def activate(*, scope, workspaceId, context):
        with view_lock:
            workspace = registry.activate(workspaceId)
            set_current(context, workspace.id)
            return workspace.view()

    @command("workspace.forget", "workspace:read", workspaceId=str)
    def forget(*, scope, workspaceId, context):
        with view_lock:
            registry.forget(workspaceId)
            if current(context) == workspaceId:
                set_current(context, None)
            return {"removed": workspaceId}

    @command("entries.list", "workspace:read", workspaceId=str, directory=str, offset=int, limit=int, query=str)
    def entries(*, scope, workspaceId, directory, offset, limit, query, context):
        with view_lock:
            store = require_workspace(context, workspaceId)
        page = store.list_entries(directory, offset, limit, query)
        context.check_cancelled()
        with view_lock:
            if current(context) == workspaceId and not query:
                registry.remember(workspaceId, directory)
        return page

    @command("entries.preview", "workspace:read", workspaceId=str, entryId=str)
    def preview(*, scope, workspaceId, entryId, context):
        with view_lock:
            return {"text": require_workspace(context, workspaceId).preview(entryId)}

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

    return app
