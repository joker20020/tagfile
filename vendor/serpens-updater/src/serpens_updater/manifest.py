"""Wire format shared by the updater and the release publisher."""

import base64
import binascii
from dataclasses import dataclass
import json
import re
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidSignature

MAX_MANIFEST = 256 * 1024
MAX_ARTIFACT = 2 * 1024**3
TARGETS = {f"{platform}-{arch}-{mode}"
           for platform, arch in (("windows", "x86_64"), ("linux", "x86_64"),
                                  ("macos", "x86_64"), ("macos", "arm64"))
           for mode in ("brownfield", "isolation")}


def version_tuple(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}", value):
        raise ValueError("Expected a numeric major.minor.patch version")
    return tuple(map(int, value.split(".")))


def https_url(value):
    if not isinstance(value, str) or len(value) > 8192 or any(c.isspace() or ord(c) < 32 for c in value) or "\\" in value:
        raise ValueError("Expected an HTTPS URL")
    parts = urlsplit(value)
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.fragment):
        raise ValueError("Expected an HTTPS URL without credentials or a fragment")
    return value


def _canonical(payload):
    return json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("ascii")


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate update field {key}")
        result[key] = value
    return result


@dataclass(frozen=True)
class Release:
    version: str
    notes: str
    url: str
    sha256: str
    size: int


def _validate(payload):
    if type(payload["schema"]) is not int or payload["schema"] != 1:
        raise ValueError("Unsupported update manifest schema")
    if not re.fullmatch(r"[a-z][a-z0-9-]+", payload["app"]):
        raise ValueError("Invalid update app ID")
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", payload["channel"]):
        raise ValueError("Invalid update channel")
    version_tuple(payload["version"])
    notes = payload.get("notes", "")
    if not isinstance(notes, str) or len(notes) > 4096:
        raise ValueError("Invalid release notes")
    artifacts = payload["artifacts"]
    if not isinstance(artifacts, dict) or not artifacts or artifacts.keys() - TARGETS:
        raise ValueError("Invalid update targets")
    releases = {}
    for target, artifact in artifacts.items():
        url = https_url(artifact["url"])
        digest, size = artifact["sha256"], artifact["size"]
        if not re.fullmatch(r"[0-9a-f]{64}", digest) or type(size) is not int or not 0 < size <= MAX_ARTIFACT:
            raise ValueError("Invalid artifact digest or size")
        releases[target] = Release(payload["version"], notes, url, digest, size)
    return releases


def sign_manifest(payload, key):
    _validate(payload)
    signature = base64.b64encode(key.sign(_canonical(payload))).decode("ascii")
    raw = _canonical({"release": payload, "signature": signature})
    if len(raw) > MAX_MANIFEST:
        raise ValueError("Update manifest exceeds its size limit")
    return raw


def parse_manifest(raw, key, app_id, channel, target):
    if len(raw) > MAX_MANIFEST:
        raise ValueError("Update manifest exceeds its size limit")
    try:
        envelope = json.loads(raw, object_pairs_hook=_unique)
        payload = envelope["release"]
        signature = base64.b64decode(envelope["signature"], validate=True)
        key.verify(signature, _canonical(payload))
        if payload["app"] != app_id or payload["channel"] != channel:
            raise ValueError("Update app or channel does not match")
        return _validate(payload).get(target)
    except (InvalidSignature, binascii.Error) as error:
        raise ValueError("Invalid update signature") from error
    except (AttributeError, KeyError, TypeError, RecursionError) as error:
        raise ValueError("Invalid update manifest") from error
