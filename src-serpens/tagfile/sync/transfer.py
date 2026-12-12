from hashlib import sha256
import os
from tempfile import NamedTemporaryFile


BLOCK_SIZE = 1024 * 1024
MAX_BLOCKS = 65_536


def validate_digest(digest):
    if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("摘要格式无效")
    return digest


def validate_manifest(manifest):
    if not isinstance(manifest, dict) or set(manifest) != {"version", "size", "sha256", "blocks"}:
        raise ValueError("内容清单格式无效")
    size = manifest["size"]
    blocks = manifest["blocks"]
    if (manifest["version"] != 1 or type(size) is not int or not 0 <= size <= MAX_BLOCKS * BLOCK_SIZE
            or not isinstance(blocks, list) or len(blocks) != (size + BLOCK_SIZE - 1) // BLOCK_SIZE):
        raise ValueError("内容清单大小无效")
    validate_digest(manifest["sha256"])
    for block in blocks:
        validate_digest(block)


class BlockStore:
    """Keep verified chunks reusable across files and process restarts."""

    def __init__(self, root):
        self.root = root

    def _path(self, digest):
        return self.root / validate_digest(digest)

    def put(self, digest, block):
        path = self._path(digest)
        if not 0 < len(block) <= BLOCK_SIZE or sha256(block).hexdigest() != digest:
            raise ValueError("内容块校验失败")
        if path.exists():
            try:
                if self.get(digest) == block:
                    return
            except ValueError:
                pass
        self.root.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=self.root, prefix=".chunk-", delete=False) as stream:
            staging = self.root / os.path.basename(stream.name)
            try:
                stream.write(block)
                stream.flush()
                os.fsync(stream.fileno())
            except BaseException:
                stream.close()
                staging.unlink(missing_ok=True)
                raise
        try:
            staging.replace(path)
        finally:
            staging.unlink(missing_ok=True)

    def get(self, digest):
        with self._path(digest).open("rb") as stream:
            block = stream.read(BLOCK_SIZE + 1)
        if not 0 < len(block) <= BLOCK_SIZE or sha256(block).hexdigest() != digest:
            raise ValueError("本机内容块校验失败")
        return block

    def discard(self, digest):
        self._path(digest).unlink(missing_ok=True)

    def scan(self, path):
        blocks = []
        checksum = sha256()
        initial = path.stat()
        if initial.st_size > MAX_BLOCKS * BLOCK_SIZE:
            raise ValueError("文件大小超过同步清单上限")
        with path.open("rb") as stream:
            while block := stream.read(BLOCK_SIZE):
                checksum.update(block)
                digest = sha256(block).hexdigest()
                self.put(digest, block)
                blocks.append(digest)
        current = path.stat()
        if (current.st_size, current.st_mtime_ns, current.st_ino) != (
                initial.st_size, initial.st_mtime_ns, initial.st_ino):
            raise OSError("文件在生成同步清单期间变动")
        return {"version": 1, "size": initial.st_size, "sha256": checksum.hexdigest(), "blocks": blocks}

    def missing(self, manifest):
        validate_manifest(manifest)
        missing = []
        for digest in dict.fromkeys(manifest["blocks"]):
            try:
                self.get(digest)
            except (FileNotFoundError, ValueError):
                missing.append(digest)
        return missing

    def install(self, manifest, target):
        validate_manifest(manifest)
        checksum = sha256()
        total = 0
        with NamedTemporaryFile(dir=target.parent, prefix=".tagfile-writing-", delete=False) as stream:
            staged = target.parent / os.path.basename(stream.name)
            try:
                for index, digest in enumerate(manifest["blocks"]):
                    block = self.get(digest)
                    if len(block) != min(BLOCK_SIZE, manifest["size"] - index * BLOCK_SIZE):
                        raise ValueError("内容块长度与清单不符")
                    stream.write(block)
                    checksum.update(block)
                    total += len(block)
                if total != manifest["size"] or checksum.hexdigest() != manifest["sha256"]:
                    raise ValueError("文件长度或摘要与内容清单不符")
                stream.flush()
                os.fsync(stream.fileno())
            except BaseException:
                stream.close()
                staged.unlink(missing_ok=True)
                raise
        try:
            staged.replace(target)
        finally:
            staged.unlink(missing_ok=True)
