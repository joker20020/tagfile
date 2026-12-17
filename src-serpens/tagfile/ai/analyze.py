"""Workspace-bound analysis, directory permissions, and persistent deduplication."""

from collections import OrderedDict
from concurrent.futures import CancelledError
import json
from pathlib import PurePosixPath
from threading import RLock
from uuid import UUID, uuid4

from pydantic import ValidationError

from .extract import IMAGE_EXTENSIONS, TEXT_EXTENSIONS, ExtractionError, content_digest, extract, image_preview
from .providers import ProviderError, Providers, Suggestions, request_suggestions, test_connection
from .review import Review, _entry_revision, field_revision, fingerprint
from .video import SAMPLER_VERSION, VIDEO_FORMATS, normalize_clip, probe_video
from ..workspace.records import read_json, write_json


MAX_BATCH = 64
TEMPLATE_VERSION = 2
ANALYSIS_EXTENSIONS = TEXT_EXTENSIONS | IMAGE_EXTENSIONS | {".pdf"}


class AnalysisService:
    def __init__(self, device_dir, registry, jobs, *, request_model=request_suggestions, credentials=None):
        self.directory = device_dir / "ai"
        self.registry = registry
        self.jobs = jobs
        self.providers = Providers(device_dir, credentials)
        self.request_model = request_model
        self.lock = RLock()
        self.review_store = Review(self.directory, self.lock, self._target)
        self.active = {}
        self.previews = OrderedDict()
        self.analysis_locks = [RLock() for _ in range(64)]

    def settings(self):
        return self.providers.settings()

    def configure(self, role, endpoint, model, api_key=None, provider="custom"):
        return self.providers.configure(role, endpoint, model, api_key, provider)

    def test(self, role):
        return test_connection(self.providers.config(role))

    def _rules_path(self, workspace_id):
        return self.directory / str(UUID(workspace_id)) / "permissions.json"

    def _rules(self, workspace_id):
        path = self._rules_path(workspace_id)
        return read_json(path) if path.exists() else {}

    def rules(self, workspace_id):
        self.registry.get(workspace_id)
        with self.lock:
            return [{key: rule[key] for key in ("directoryId", "path", "background", "autoWrite", "allowExternal")}
                    for rule in self._rules(workspace_id).values()]

    @staticmethod
    def _external_identity(path):
        path = path.resolve(strict=True)
        stat = path.stat()
        return fingerprint([str(path), stat.st_dev, stat.st_ino])

    def permission(self, workspace_id, directory_id, background, auto_write, allow_external=False):
        store = self.registry.store(workspace_id)
        with self.lock, store._lock:
            row = {"directoryId": directory_id, "path": "", "background": bool(background),
                   "autoWrite": bool(auto_write), "allowExternal": bool(allow_external)}
            rules = self._rules(workspace_id)
            if not (background or auto_write or allow_external):
                rules.pop(directory_id, None)
                write_json(self._rules_path(workspace_id), rules)
                return row
            if directory_id:
                path = store.entry_path(directory_id)
                entry = store._entry(path, store._metadata(store._internal))
                if entry["id"] != directory_id or not (entry["directory"] or entry["kind"] == "link"):
                    raise ValueError("请选择要授权的文件夹或外部链接。")
                row["path"] = entry["path"]
                if allow_external and entry["kind"] == "link":
                    row["target"] = self._external_identity(store.links.target(directory_id))
                elif allow_external or entry["kind"] == "link":
                    raise ValueError("外部链接需要单独授权。")
            elif allow_external:
                raise ValueError("请选中具体外部链接进行授权。")
            row["models"] = {role: [options["endpoint"], options["model"], options["provider"]]
                             for role, options in self.settings().items() if options is not None}
            rules[directory_id] = row
            write_json(self._rules_path(workspace_id), rules)
            return {key: row[key] for key in ("directoryId", "path", "background", "autoWrite", "allowExternal")}

    def _target(self, store, entry_id):
        path = store.entry_path(entry_id)
        entry = store._entry(path, store._metadata(store._internal))
        if entry_id != entry["id"]:
            raise ValueError("目标条目已更换，请刷新后重新选择。")
        if entry["kind"] == "link":
            rule = self._rules(store.workspace_id).get(entry_id, {})
            if not rule.get("allowExternal"):
                raise PermissionError("此设备尚未授权分析该外部链接。")
            target = store.links.target(entry_id)
            if self._external_identity(target) != rule["target"]:
                raise PermissionError("外部链接绑定已改变，请重新授权。")
            path = target.resolve(strict=True)
            if path.is_dir():
                raise ExtractionError("请从外部文件夹选取文件并添加为文件链接后进行分析。")
        return entry, path

    def _rule_for(self, store, entry):
        rules = self._rules(store.workspace_id)
        if entry["kind"] == "link":
            return rules.get(entry["id"], {})
        metadata = store._metadata(store._internal)
        for parent in PurePosixPath(entry["path"]).parents:
            if parent == PurePosixPath("."):
                return rules.get("", {})
            folder = store._entry(store._resolve(parent.as_posix()), metadata)
            if folder["id"] in rules:
                return rules[folder["id"]]
        return {}

    def _manifest(self, store, entry_ids, directory_id):
        ids = list(dict.fromkeys(entry_ids))
        if directory_id is not None:
            parent = store.entry_path(directory_id) if directory_id else store.root
            with store._lock:
                metadata = store._metadata(store._internal)
                if directory_id and store._entry(parent, metadata)["id"] != directory_id:
                    raise ValueError("目录条目已更换，请重新选择。")
                if parent.is_file() and directory_id and parent.suffix.casefold() == ".taglink":
                    return [directory_id]
                pending = [parent]
                while pending:
                    folder = pending.pop()
                    for path in sorted(folder.iterdir()):
                        if path.name.casefold() in {".tagfile", ".ts"} or path.is_symlink() or path.is_junction():
                            continue
                        if path.is_dir():
                            pending.append(path)
                        elif path.suffix.casefold() in ANALYSIS_EXTENSIONS:
                            entry = store._entry(path, metadata)
                            store.remember(entry["id"], entry["path"])
                            ids.append(entry["id"])
                        if len(set(ids)) > MAX_BATCH:
                            raise ValueError(f"单次最多分析 {MAX_BATCH} 个文件，请选取较小的范围。")
        if not ids:
            raise ValueError("所选范围没有可分析的文件。")
        if len(ids) > MAX_BATCH:
            raise ValueError(f"单次最多分析 {MAX_BATCH} 个文件，请选取较小的范围。")
        return list(dict.fromkeys(ids))

    @staticmethod
    def _allowed(schema):
        tags = list(dict.fromkeys(item["title"] for group in schema["groups"] for item in group.get("children", [])))
        fields = [row for row in schema["fields"] if not row["archived"]]
        inputs = {"reusableTags": tags, "allowedFields": fields}
        if len(json.dumps(inputs, ensure_ascii=False).encode("utf-8")) > 22_000:
            raise ValueError("可用标签和字段定义超出分析预算。")
        return inputs

    def _check_model_permission(self, entry, rule, config, background):
        approved = rule.get("models", {}).get(config.role)
        identity = [config.endpoint, config.model]
        allowed = approved == [*identity, config.provider] or (config.provider == "custom" and approved == identity)
        if (background and not (allowed and rule.get("background"))) or (entry["kind"] == "link" and not allowed):
            raise PermissionError("该目录或外部链接尚未授权使用当前模型。")
        return bool(allowed and rule.get("autoWrite"))

    def video_info(self, workspace_id, entry_id):
        store = self.registry.store(workspace_id)
        try:
            with self.lock, store._lock:
                _, path = self._target(store, entry_id)
        except PermissionError:
            return None
        return probe_video(path) if path.suffix.casefold() in VIDEO_FORMATS and path.is_file() else None

    @staticmethod
    def _clip_selection(clip, entry_ids, directory_id):
        clip = normalize_clip(clip)
        if clip is not None and (len(entry_ids) != 1 or directory_id is not None):
            raise ValueError("请单独选择一个视频来指定分析片段。")
        return clip

    @staticmethod
    def _approval(extraction, revision, schema, config):
        approved = (extraction.digest, revision, field_revision(schema), config.version)
        if "clip" in extraction.coverage:
            return approved + (fingerprint(extraction.images),)
        return approved

    def preview(self, workspace_id, entry_ids, directory_id=None, *, clip=None):
        store = self.registry.store(workspace_id)
        clip = self._clip_selection(clip, entry_ids, directory_id)
        ids = self._manifest(store, entry_ids, directory_id)
        rows = []
        approved = {}
        for entry_id in ids:
            try:
                with self.lock, store._lock:
                    entry, path = self._target(store, entry_id)
                    schema = store.catalog.read()
                    rule = self._rule_for(store, entry)
                extraction = extract(path, clip=clip)
                config = self.providers.config(extraction.role)
                self._check_model_permission(entry, rule, config, False)
                fields = self._allowed(schema)["allowedFields"]
                approved[entry_id] = self._approval(extraction, _entry_revision(entry), schema, config)
                rows.append({"entryId": entry_id, "path": entry["path"], "role": config.role, "model": config.model,
                             "endpoint": config.endpoint, "fields": fields,
                             "coverage": extraction.coverage, "segments": extraction.segments,
                             "images": [image_preview(image) for image in extraction.images]})
            except (KeyError, OSError, ValueError) as error:
                rows.append({"entryId": entry_id, "error": str(error)})
        token = None
        if approved:
            token = str(uuid4())
            with self.lock:
                self.previews[token] = ((workspace_id, directory_id, frozenset(entry_ids), clip), approved)
                if len(self.previews) > 64:
                    self.previews.popitem(last=False)
        return {"token": token, "entries": rows}

    def suggestions(self, workspace_id, entry_id=None):
        self.registry.get(workspace_id)
        return self.review_store.list(workspace_id, entry_id)

    def review(self, workspace_id, suggestion_id, action, value=None):
        return self.review_store.decision(self.registry.store(workspace_id), suggestion_id, action, value)

    def analyze(self, workspace_id, entry_ids, notify=None, *, directory_id=None, background=False, preview_token=None,
                clip=None):
        store = self.registry.store(workspace_id)
        clip = self._clip_selection(clip, entry_ids, directory_id)
        if clip is not None and (background or preview_token is None):
            raise PermissionError("视频分析需要先选择片段并确认预览。")
        if background and directory_id is not None and not self._rules(workspace_id).get(directory_id, {}).get("background"):
            raise PermissionError("此目录未授权后台分析。")
        approved = {}
        if preview_token is not None:
            with self.lock:
                preview = self.previews.get(preview_token)
                if preview is None or preview[0] != (workspace_id, directory_id, frozenset(entry_ids), clip):
                    raise PermissionError("预览与当前分析范围不一致，请重新预览。")
                approved = preview[1]
            ids = list(approved)
        else:
            ids = self._manifest(store, entry_ids, directory_id)
        versions = self.providers.versions()
        batch = (workspace_id, tuple(sorted(ids)), tuple(sorted(versions.items())), background, fingerprint(approved), clip)

        def work(progress):
            try:
                results = []
                for index, entry_id in enumerate(ids):
                    def check():
                        progress(index, len(ids))

                    check()
                    try:
                        result = self._analyze_one(store, entry_id, versions, background, check, approved.get(entry_id), clip)
                    except (OSError, KeyError, ValueError) as error:
                        result = {"entryId": entry_id, "status": "failed", "error": str(error)}
                    results.append(result)
                progress(len(ids), len(ids))
                if len(results) == 1 and results[0]["status"] == "failed":
                    raise ValueError(results[0]["error"])
                return {"entries": results}
            finally:
                with self.lock:
                    self.active.pop(batch, None)

        with self.lock:
            existing = self.active.get(batch)
            if existing is not None:
                return self.jobs.get(workspace_id, existing["id"]) or existing.copy()
            job = self.jobs.submit(workspace_id, "ai.analyze", work, notify=notify)
            self.active[batch] = job
            return job

    def _analyze_one(self, store, entry_id, versions, background, check, approved, clip):
        with self.lock, store._lock:
            entry, path = self._target(store, entry_id)
            rule = self._rule_for(store, entry)
            if background and not rule.get("background"):
                raise PermissionError("此目录未授权后台分析。")
            schema = store.catalog.read()
            snapshot = _entry_revision(entry)
        extraction = extract(path, clip=clip)
        check()
        if extraction.role not in versions:
            raise ProviderError("发起分析时尚未配置适用的模型。")
        config = self.providers.config(extraction.role, versions[extraction.role])
        if approved is not None and approved != self._approval(extraction, snapshot, schema, config):
            return {"entryId": entry_id, "status": "stale", "error": "预览后文件或模型配置已改变，请重新预览。"}
        self._check_model_permission(entry, rule, config, background)
        source_parts = [store.workspace_id, entry_id, extraction.digest, config.role, config.endpoint,
                        config.model, TEMPLATE_VERSION, field_revision(schema)]
        if config.provider != "custom":
            source_parts.append(config.provider)
        if clip is not None:
            source_parts.extend((SAMPLER_VERSION, clip))
        source_key = fingerprint(source_parts)
        key = fingerprint([source_key, config.version])
        lock = self.analysis_locks[int(key[:4], 16) % len(self.analysis_locks)]
        while not lock.acquire(timeout=0.2):
            check()
        try:
            return self._request(store, entry, snapshot, schema, extraction, config, source_key, key, background, check)
        finally:
            lock.release()

    def _request(self, store, entry, snapshot, schema, extraction, config, source_key, key, background, check):
        entry_id = entry["id"]
        source = {"kind": "ai", "model": config.model, "role": config.role, "digest": extraction.digest,
                  "analysisKey": source_key, "schemaVersion": field_revision(schema)}
        if "clip" in extraction.coverage:
            source["clip"] = extraction.coverage["clip"]
        with self.lock, store._lock:
            fresh, path = self._target(store, entry_id)
            rule = self._rule_for(store, fresh)
            automatic = self._check_model_permission(fresh, rule, config, background)
            self.providers.config(config.role, config.version)
            if (_entry_revision(fresh) != snapshot or content_digest(path) != extraction.digest
                    or field_revision(store.catalog.read()) != source["schemaVersion"]):
                return {"entryId": entry_id, "status": "stale", "coverage": extraction.coverage}
            state = self.review_store.state(store.workspace_id)
            previous = state["completed"].get(key)
            if previous and previous["expected"] == snapshot:
                if automatic:
                    check()
                    self.review_store.apply_automatically(store, state, previous["suggestionIds"])
                    previous["expected"] = _entry_revision(self._target(store, entry_id)[0])
                    self.review_store.save(store.workspace_id, state)
                return {"entryId": entry_id, "status": "cached", **{k: v for k, v in previous.items() if k != "expected"}}
            if any(origin.get("analysisKey") == source_key for values in fresh.get("sources", {}).values()
                   for origin in values.values() if isinstance(origin, dict)):
                return {"entryId": entry_id, "status": "cached", "coverage": extraction.coverage, "suggestionIds": []}

        annotation_schema = self._allowed(schema)
        try:
            result = Suggestions.model_validate(self.request_model(config, annotation_schema, extraction, check))
        except CancelledError:
            raise
        except ValidationError:
            raise ProviderError("模型返回的结构化结果不符合要求。") from None
        except ProviderError:
            raise
        except Exception:
            raise ProviderError("模型请求无法完成，请检查连接和模型设置。") from None

        check()
        with self.lock, store._lock:
            fresh, path = self._target(store, entry_id)
            automatic = self._check_model_permission(fresh, self._rule_for(store, fresh), config, background)
            if (_entry_revision(fresh) != snapshot or content_digest(path) != extraction.digest
                    or self.providers.versions().get(config.role) != config.version
                    or field_revision(store.catalog.read()) != source["schemaVersion"]):
                return {"entryId": entry_id, "status": "stale", "coverage": extraction.coverage}
            state = self.review_store.state(store.workspace_id)
            for old in state["rows"].values():
                if (old["entryId"] == entry_id and old["status"] == "pending"
                        and (old["expectedRevision"] != snapshot or old["source"]["digest"] != extraction.digest
                             or old["expectedFields"] != source["schemaVersion"])):
                    old["status"] = "stale"
            ids, rejected = self.review_store.add(store, state, fresh, schema, extraction, result, key, source)
            summary = {"suggestionIds": ids, "invalidCandidates": rejected, "coverage": extraction.coverage,
                       "model": config.model, "role": config.role}
            state["completed"][key] = {"expected": snapshot, **summary}
            self.review_store.save(store.workspace_id, state)
            if automatic:
                check()
                self.review_store.apply_automatically(store, state, ids)
                state["completed"][key]["expected"] = _entry_revision(self._target(store, entry_id)[0])
                self.review_store.save(store.workspace_id, state)
            return {"entryId": entry_id, "status": "completed", **summary}
