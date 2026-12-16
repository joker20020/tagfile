"""Run isolated media workers from either Python source or native extensions."""

import json
from pathlib import Path
import sys


def worker_command(module, *args):
    # The private interpreter does not know the application import root. A compiled
    # extension cannot be executed as a script or with -m.
    root = Path(__file__).resolve().parents[2]
    executable = Path(sys.executable)
    if executable.name.lower() == "pythonw.exe":
        # The installed GUI uses pythonw. Workers need reliable stdin/stdout pipes.
        executable = executable.with_name("python.exe")
    search = [str(root)]
    if sys.platform == "linux":
        # Match the private site-packages path in the Serpens Ubuntu launcher.
        packages = executable.parents[1] / "lib" / "python3.12" / "site-packages"
        if packages.is_dir():
            search.append(str(packages))
    bootstrap = (
        "import importlib, json, sys; "
        "sys.path[:0] = json.loads(sys.argv.pop(1)); "
        "importlib.import_module(sys.argv.pop(1)).run_worker()"
    )
    return [str(executable), "-I", "-B", "-c", bootstrap, json.dumps(search), module, *args]
