import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import sleep


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, prefix=".writing-", delete=False) as stream:
        staged = Path(stream.name)
        try:
            stream.write(json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            staged.unlink(missing_ok=True)
            raise
    try:
        # Windows scanners and indexers can briefly hold either file without delete sharing.
        for delay in (0.02, 0.04, 0.08, 0.16, 0.32):
            try:
                staged.replace(path)
                return
            except PermissionError as error:
                if getattr(error, "winerror", None) not in (5, 32, 33):
                    raise
                sleep(delay)
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)
