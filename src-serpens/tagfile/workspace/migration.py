from hashlib import file_digest, sha256
import json
from pathlib import Path

from .files import inventory, _identity


def describe(root: Path) -> dict:
    skipped = []
    paths = inventory(root, skipped=skipped)
    files = [file for file in paths if file.is_file()]
    return {"files": len(files), "bytes": sum(file.stat().st_size for file in files),
            "directories": len(paths) - len(files), "skipped": sorted(set(skipped))}


def fingerprint(root: Path) -> str:
    before = _identity(root)
    paths = sorted(inventory(root), key=lambda path: path.relative_to(root).as_posix())
    observed = [(path, _identity(path)) for path in paths]
    digest = sha256()
    for path, identity in observed:
        if path.is_dir():
            value = None
        else:
            with path.open("rb") as stream:
                value = file_digest(stream, "sha256").hexdigest()
        row = (path.relative_to(root).as_posix(), value)
        digest.update(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        if _identity(path) != identity:
            raise OSError("核对时检测到文件变化")
    if _identity(root) != before or set(inventory(root)) != set(paths):
        raise OSError("核对时检测到目录变化")
    return digest.hexdigest()
