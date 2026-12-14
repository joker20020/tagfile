"""Background update checks and verified installer staging."""

import base64
from dataclasses import dataclass
from functools import partial
import hashlib
from http.client import HTTPException
import logging
from pathlib import Path
import re
import tempfile
from threading import Event, Lock, Thread
import time
import tomllib
from urllib.request import HTTPRedirectHandler, Request, build_opener

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .manifest import MAX_MANIFEST, https_url, parse_manifest, version_tuple

_log = logging.getLogger(__name__)


class HTTPSRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        https_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_https(url, *, timeout=None):
    if timeout is None:
        timeout = Settings.request_timeout_seconds
    request = Request(https_url(url), headers={"User-Agent": "Serpens-Updater/1"})
    return build_opener(HTTPSRedirect()).open(request, timeout=timeout)


@dataclass(frozen=True)
class Settings:
    endpoints: tuple[str, ...]
    public_key: Ed25519PublicKey
    channel: str
    interval_seconds: int
    auto_download: bool
    request_timeout_seconds: int = 10
    manifest_timeout_seconds: int = 30
    download_timeout_seconds: int = 1200
    package_check_timeout_seconds: int = 10

    @classmethod
    def load(cls, path: Path):
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        endpoints = data["endpoints"]
        if not isinstance(endpoints, list) or not 1 <= len(endpoints) <= 8:
            raise ValueError("Configure one to eight update endpoints")
        interval = data.get("interval_seconds", 3600)
        auto_download = data.get("auto_download", False)
        channel = data.get("channel", "stable")
        if not isinstance(channel, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", channel):
            raise ValueError("Invalid update channel")
        if type(interval) is not int or not 60 <= interval <= 86400 or type(auto_download) is not bool:
            raise ValueError("Invalid update interval or auto_download setting")
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(data["public_key"], validate=True))
        timeouts = {}
        for name in ("request_timeout_seconds", "manifest_timeout_seconds",
                     "download_timeout_seconds", "package_check_timeout_seconds"):
            value = data.get(name, getattr(cls, name))
            if type(value) is not int or not 1 <= value <= 86400:
                raise ValueError(f"Invalid {name}")
            timeouts[name] = value
        return cls(tuple(map(https_url, endpoints)), key, channel, interval, auto_download, **timeouts)


class Updater:
    def __init__(self, settings, app_id, current, target, cache, *, fetch=None, on_change=None):
        self.settings = settings
        self.app_id = app_id
        self.current = version_tuple(current)
        self.target = target
        self.cache = cache
        self.fetch = fetch if fetch is not None else partial(fetch_https, timeout=settings.request_timeout_seconds)
        self.on_change = on_change
        self._operation = Lock()
        self._stop = Event()
        self._thread = None
        self.release = None
        self.ready = None
        self._result = self.result("idle")

    def result(self, state, error=""):
        release = self.release
        return {"state": state, "version": release.version if release else "",
                "notes": release.notes if release else "", "error": error}

    def _set(self, state, error=""):
        result = self.result(state, error)
        changed = result != self._result
        self._result = result
        if changed and self.on_change is not None:
            self.on_change(self.status())
        return self.status()

    def status(self):
        return self._result.copy()

    def start(self):
        def poll():
            while not self._stop.is_set():
                result = self.check()
                if self.settings.auto_download and result["state"] == "available":
                    self.download()
                self._stop.wait(self.settings.interval_seconds)

        self._thread = Thread(target=poll, name="serpens-updater", daemon=True)
        self._thread.start()

    def close(self):
        self._stop.set()
        # A live download owns its temporary file and removes it before leaving.
        if self._operation.acquire(blocking=False):
            try:
                self._discard()
            finally:
                self._operation.release()

    def _discard(self):
        if self.ready is not None:
            self._remove(self.ready)
            self.ready = None

    @staticmethod
    def _remove(path):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            _log.warning("Could not delete an updater staging file")

    def check(self):
        if not self._operation.acquire(blocking=False):
            return self.result("busy")
        try:
            if self._stop.is_set():
                return self.status()
            self._set("checking")
            for url in self.settings.endpoints:
                try:
                    with self.fetch(url) as response:
                        raw = self._read_manifest(response)
                    release = parse_manifest(raw, self.settings.public_key, self.app_id,
                                             self.settings.channel, self.target)
                except (HTTPException, OSError, ValueError):
                    _log.warning("Update endpoint could not produce a verified manifest")
                    continue
                if release and version_tuple(release.version) <= self.current:
                    release = None
                if release != self.release:
                    self._discard()
                    self.release = release
                return self._set("ready" if self.ready else "available" if release else "up_to_date")
            return self._set("error", "feed_unavailable")
        finally:
            if self._stop.is_set():
                self._discard()
            self._operation.release()

    def _read_manifest(self, response):
        chunks = bytearray()
        deadline = time.monotonic() + self.settings.manifest_timeout_seconds
        while len(chunks) <= MAX_MANIFEST:
            self._check_deadline(deadline)
            chunk = response.read1(min(65536, MAX_MANIFEST + 1 - len(chunks)))
            if not chunk:
                break
            chunks.extend(chunk)
        return bytes(chunks)

    def _check_deadline(self, deadline):
        if self._stop.is_set() or time.monotonic() > deadline:
            raise TimeoutError("Update request interrupted or timed out")

    def download(self, check_cancelled=lambda: None):
        if not self._operation.acquire(blocking=False):
            return self.result("busy")
        path = None
        try:
            if self._stop.is_set() or self.release is None:
                return self.result("error", "no_update")
            if self.ready is not None:
                return self._set("ready")
            self._set("downloading")
            release = self.release
            suffix = {"windows": ".exe", "linux": ".deb", "macos": ".app.zip"}[self.target.split("-")[0]]
            self.cache.mkdir(parents=True, exist_ok=True, mode=0o700)
            deadline = time.monotonic() + self.settings.download_timeout_seconds
            digest, length = hashlib.sha256(), 0
            with tempfile.NamedTemporaryFile(dir=self.cache, prefix=f"{release.version}-",
                                             suffix=suffix, delete=False) as output:
                path = Path(output.name)
                with self.fetch(release.url) as response:
                    while True:
                        self._check_deadline(deadline)
                        check_cancelled()
                        chunk = response.read1(min(256 * 1024, release.size + 1 - length))
                        if not chunk:
                            break
                        length += len(chunk)
                        if length > release.size:
                            raise ValueError("Unexpected installer size")
                        digest.update(chunk)
                        output.write(chunk)
            if (length, digest.hexdigest()) != (release.size, release.sha256):
                raise ValueError("Installer failed integrity verification")
            self._check_deadline(deadline)
            check_cancelled()
            self.ready, path = path, None
            return self._set("ready")
        except ValueError:
            return self._set("error", "invalid_download")
        except (HTTPException, OSError):
            return self._set("error", "download_failed")
        finally:
            if path is not None:
                self._remove(path)
                if self._result["state"] == "downloading":
                    self._set("available")
            if self._stop.is_set():
                self._discard()
            self._operation.release()

    def install(self, version, launch, quit_app):
        if not self._operation.acquire(blocking=False):
            return self.result("busy")
        try:
            release, path = self.release, self.ready
            if self._stop.is_set() or path is None or release.version != version:
                return self.result("error", "update_not_ready")
            try:
                with path.open("rb") as file:
                    digest = hashlib.file_digest(file, "sha256").hexdigest()
                if path.stat().st_size != release.size or digest != release.sha256:
                    self._discard()
                    return self._set("error", "invalid_download")
                launch(path, release)
            except OSError:
                return self._set("error", "install_unavailable")
            self._stop.set()
            self.ready = None  # Ownership passed to the installer.
            quit_app()
            return self._set("installing")
        finally:
            self._operation.release()
