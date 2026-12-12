import os
from pathlib import Path
import subprocess


def preview_text(path: Path) -> str | None:
    if not path.is_file() or path.suffix.casefold() not in {".txt", ".md", ".log", ".csv", ".json"}:
        return None
    with path.open("rb") as stream:
        return stream.read(8192).decode("utf-8-sig", errors="replace")


def open_default(path: Path) -> None:
    if os.name == "nt":
        os.startfile(path)
    else:
        subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
