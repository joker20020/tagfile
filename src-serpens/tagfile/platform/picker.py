"""One native file or directory chooser per desktop application."""

import sys
from threading import Lock

from serpens import CommandContext


def create_picker(pick_folder=None):
    dialog_lock = Lock()

    def pick_external(kind: str, context: CommandContext):
        if not dialog_lock.acquire(blocking=False):
            raise RuntimeError("已有一个文件选择器打开")
        try:
            context.check_cancelled()
            if kind == "directory" and pick_folder:
                selected = pick_folder()
            elif sys.platform == "win32":
                from .windows import choose_file, choose_folder

                selected = (choose_folder if kind == "directory" else choose_file)()
            else:
                from .linux import choose_file, choose_folder

                selected = (choose_folder if kind == "directory" else choose_file)(check_cancelled=context.check_cancelled)
            context.check_cancelled()
            return selected
        finally:
            dialog_lock.release()

    return pick_external
