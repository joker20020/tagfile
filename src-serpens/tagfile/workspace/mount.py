from stat import S_ISDIR
from uuid import UUID

from .records import read_json


def is_utf8_path(value: str) -> bool:
    # NTFS permits unpaired surrogates. POSIX may expose undecodable bytes
    # via surrogateescape. Never substitute characters in a file identity.
    if value.isascii():
        return True
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def root_identity(root):
    if root.resolve(strict=True) != root:
        raise ValueError("工作空间根目录已被重定向。")
    state = root.stat()
    if not S_ISDIR(state.st_mode):
        raise NotADirectoryError(root)
    return state.st_dev, state.st_ino


def workspace_marker(root):
    internal = root / ".tagfile"
    marker = internal / "workspace.json"
    if (internal.is_symlink() or internal.is_junction() or internal.is_mount()
            or marker.is_symlink() or marker.is_junction()):
        raise ValueError("工作空间标识已被重定向。")
    if marker.exists() and not marker.is_file():
        raise ValueError("工作空间标识不是普通文件。")
    return marker


def read_workspace_id(marker):
    data = read_json(marker)
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("id"), str):
        raise ValueError("工作空间格式版本或标识无效。")
    return str(UUID(data["id"]))


def verify_workspace_mount(root, workspace_id, expected_identity=None):
    identity = root_identity(root)
    if expected_identity is not None and expected_identity[1] and identity != expected_identity:
        raise ValueError("原工作空间磁盘或根目录已改变。请重新定位。")
    marker = workspace_marker(root)
    if read_workspace_id(marker) != workspace_id:
        raise ValueError("当前文件夹的工作空间标识已改变。")
    return marker.parent
