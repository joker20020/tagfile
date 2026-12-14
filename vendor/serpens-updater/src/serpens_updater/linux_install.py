"""Executed by Ubuntu's system Python after the installed application exits."""

import hashlib
import os
from pathlib import Path
import select
import subprocess
import sys


def main():
    parent, package, installed, filename, digest, timeout_ms = sys.argv[1:]
    waiter = select.poll()
    waiter.register(int(parent), select.POLLIN)
    if not waiter.poll(int(timeout_ms)):
        print(f"The application did not exit within {timeout_ms} ms.")
        return 1
    os.close(int(parent))

    archive = Path(filename)
    try:
        current = subprocess.run(
            ["/usr/bin/dpkg-query", "-W", "-f=${Version}", package], capture_output=True, text=True,
        )
        with archive.open("rb") as file:
            matches = hashlib.file_digest(file, "sha256").hexdigest() == digest
        if current.returncode or current.stdout != installed or not matches:
            print("The installation changed or the downloaded archive failed verification.")
            return 1
        result = subprocess.run(
            ["/usr/bin/pkexec", "/usr/bin/apt-get", "--no-remove", "-y", "install", str(archive)],
        )
        return result.returncode
    finally:
        archive.unlink(missing_ok=True)
        subprocess.Popen([f"/usr/bin/{package}"], cwd=archive.parent, start_new_session=True)


if __name__ == "__main__":
    raise SystemExit(main())
