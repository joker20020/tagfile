from pathlib import Path
import re

from ..workspace.records import read_json, write_json


def filename_tags(name: str, *, delimiter=" ", prefix="") -> tuple[str, list[str]]:
    match = re.fullmatch(r"(.*?)" + re.escape(prefix) + r"\[([^\[\]]+)\](\.[^/\\]+)?", name)
    if not match or not delimiter:
        return name, []
    title, tags, extension = match.groups()
    return title.rstrip() + (extension or ""), [part for part in tags.split(delimiter) if part]


def tagged_name(name: str, tags: list[str], *, delimiter=" ", prefix="") -> str:
    if not delimiter or any(char in '<>:"/\\|?*[]' for char in prefix + delimiter):
        raise ValueError("文件名标签分隔符或前缀无效")
    base, _ = filename_tags(name, delimiter=delimiter, prefix=prefix)
    if not tags:
        return base
    if any(delimiter in tag or any(char in '<>:"/\\|?*[]' or ord(char) < 32 for char in tag) for tag in tags):
        raise ValueError("标签不能写入文件名，可使用伴随文件")
    path = Path(base)
    result = f"{path.stem}{prefix}[{delimiter.join(tags)}]{path.suffix}"
    if len(result.encode("utf-16-le")) // 2 > 255:
        raise ValueError("文件名过长，可使用伴随文件")
    return result


class Sidecar:
    def __init__(self, path: Path, *, directory=None):
        if directory is None:
            directory = path.is_dir()
        self.path = path / ".ts" / "tsm.json" if directory else path.parent / ".ts" / (path.name + ".json")

    def read(self) -> dict:
        if self.path.parent.is_symlink() or self.path.parent.is_junction() or self.path.is_symlink():
            raise ValueError("伴随文件不能指向外部位置")
        return read_json(self.path) if self.path.is_file() else {}

    def tags(self) -> list[str]:
        return [row["title"] for row in self.read().get("tags", [])
                if isinstance(row, dict) and isinstance(row.get("title"), str)]

    def write(self, tags: list[str]):
        data = self.read()
        original = {row.get("title"): row for row in data.get("tags", []) if isinstance(row, dict)}
        data["tags"] = [original.get(tag, {"title": tag, "type": "sidecar"}) for tag in tags]
        write_json(self.path, data)


def transfer_sidecar(source: Path, destination: Path, *, copying: bool, check_only=False):
    previous = Sidecar(source)
    target = Sidecar(destination)
    if not previous.path.exists():
        return
    data = previous.read()
    if target.path.exists() and target.read() != data:
        raise FileExistsError(target.path)
    if check_only:
        return
    target.read()
    if not target.path.exists():
        write_json(target.path, data)
    if not copying:
        previous.path.unlink()
