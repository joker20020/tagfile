from functools import cache


def register_integrations(command, registry, jobs, device_dir, require_workspace, pick_external, activate, require_sync):
    @cache
    def synchronization():
        from .sync.service import SyncService

        return SyncService(device_dir, registry.store)

    @cache
    def analysis():
        from .ai.analyze import AnalysisService

        return AnalysisService(device_dir, registry, jobs)

    @command("sync.device", "workspace:edit", action=str, values=dict)
    def sync_device(*, scope, action, values, context):
        context.check_cancelled()
        if action == "chooseCA":
            path = pick_external("file", context)
            return str(path) if path is not None else None
        if action == "chooseWorkspace":
            folder = pick_external("directory", context)
            return activate(folder, context) if folder is not None else None
        service = synchronization()
        if action == "state":
            return {**service.identity(), "peers": service.peers(), "relay": service.relay_status()}
        if action == "relayStatus":
            return service.relay_status()
        if action == "relayConfigure":
            return service.configure_relay(values["url"], values.get("token"), ca_file=values.get("caFile"))
        if action == "relayDisable":
            return service.disable_relay()
        if action == "listen":
            result = service.listen(str(values["host"]), int(values["port"]))
            if values.get("advertise"):
                result["discoveryPort"] = service.announce()
            return result
        if action == "discover":
            return service.discover()
        if action == "stop":
            service.stop(relay=False)
            return {"stopped": True}
        if action == "pair":
            return service.pair(values["certificate"], values["fingerprint"], values.get("host", ""),
                                int(values.get("port") or 0), relay=values.get("relay", False))
        if action == "unpair":
            service.unpair(values["deviceId"])
            return {"removed": True}
        if action == "spaces":
            return service.spaces(values["deviceId"])
        if action == "join":
            root = pick_external("directory", context)
            if root is None:
                return None
            accepted = service.accept(values["workspaceId"], values["deviceId"], root)
            workspace = activate(root, context, rejoin_workspace=accepted["workspaceId"] if accepted["rejoin"] else None)
            if accepted["rejoin"]:
                jobs.submit(workspace["id"], "sync", lambda progress: service.sync(
                    workspace["id"], values["deviceId"], progress=progress,
                ))
            return {**workspace, "rejoin": accepted["rejoin"]}
        raise ValueError("未知的设备操作")

    @command("sync.workspace", "workspace:edit", workspaceId=str, action=str, values=dict)
    def sync_workspace(*, scope, workspaceId, action, values, context):
        require_sync(context, workspaceId)
        if action == "chooseDirectory":
            from .sync.checkpoints import validate_path

            folder = pick_external("directory", context)
            if folder is None:
                return None
            require_sync(context, workspaceId)
            directory = folder.resolve(strict=True)
            root = registry.get(workspaceId).root
            if not directory.is_dir() or not directory.is_relative_to(root):
                raise ValueError("请选择同步空间内的目录。")
            relative = "" if directory == root else directory.relative_to(root).as_posix()
            return validate_path(relative, empty=True)
        service = synchronization()
        if action == "state":
            return service.status(workspaceId)
        if action == "share":
            return service.share(workspaceId, values["deviceId"])
        if action == "revoke":
            return service.revoke(workspaceId, values["deviceId"])
        if action == "policy":
            return service.set_policy(workspaceId, values["directory"], bool(values["download"]))
        if action == "resolve":
            return service.resolve(workspaceId, values["conflictId"], values["candidate"])
        if action == "evict":
            return service.evict(workspaceId, values["entryId"], values["deviceId"])
        if action == "sync":
            return jobs.submit(workspaceId, "sync", lambda progress: service.sync(
                workspaceId, values["deviceId"], entry_id=values.get("entryId"), progress=progress,
            ))
        raise ValueError("未知的同步操作")

    @command("ai.settings", "workspace:edit", action=str, values=dict)
    def ai_settings(*, scope, action, values, context):
        context.check_cancelled()
        service = analysis()
        if action == "state":
            return service.settings()
        if action == "configure":
            return service.configure(values["role"], values["endpoint"], values["model"], values.get("apiKey"),
                                     values.get("provider", "custom"))
        if action == "test":
            return service.test(values["role"])
        raise ValueError("未知的模型操作")

    @command("ai.workspace", "workspace:edit", workspaceId=str, action=str, values=dict)
    def ai_workspace(*, scope, workspaceId, action, values, context):
        require_workspace(context, workspaceId)
        service = analysis()
        if action == "videoInfo":
            return service.video_info(workspaceId, values["entryId"])
        if action == "preview":
            return service.preview(workspaceId, values["entryIds"], values.get("directoryId"), clip=values.get("clip"))
        if action == "analyze":
            return service.analyze(workspaceId, values["entryIds"], directory_id=values.get("directoryId"),
                                   preview_token=values["previewToken"], clip=values.get("clip"))
        if action == "suggestions":
            return service.suggestions(workspaceId, values.get("entryId"))
        if action == "review":
            return service.review(workspaceId, values["suggestionId"], values["decision"], values.get("value"))
        if action == "rules":
            return service.rules(workspaceId)
        if action == "permission":
            return service.permission(workspaceId, values["directoryId"], bool(values["background"]),
                                      bool(values["autoWrite"]), bool(values.get("allowExternal")))
        raise ValueError("未知的 AI 操作")

    if (device_dir / "sync" / "relay.json").is_file():
        synchronization().relay_status()
    return synchronization, analysis
