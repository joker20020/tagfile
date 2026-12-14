"""Replace a writable, directly distributed .app after identity and native code checks."""

import json
from pathlib import Path
import platform
import plistlib
import re
import shutil
import stat
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile, BadZipFile


def extract_app(path, root):
    total = 0
    with ZipFile(path) as archive:
        if len(archive.filelist) > 100000:
            raise OSError("Too many archive entries")
        for entry in archive.infolist():
            parts = entry.filename.removesuffix("/").split("/")
            mode = entry.external_attr >> 16
            total += entry.file_size
            if (not parts[0].endswith(".app") or any(p in ("", ".", "..") or "\\" in p or ":" in p for p in parts)
                    or total > 4 * 1024**3 or stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR)):
                raise OSError("Invalid application archive")
            dest = root.joinpath(*parts)
            if entry.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as source, dest.open("xb") as output:
                    shutil.copyfileobj(source, output)
                dest.chmod(0o755 if mode & 0o111 else 0o644)
    apps = list(root.iterdir())
    if len(apps) != 1 or not apps[0].is_dir():
        raise OSError("Expected one application bundle")
    return apps[0]


def verify_metadata(app, config, version):
    info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    manifest = json.loads((app / "Contents/Resources/serpens/manifest.json").read_bytes())
    if (info.get("CFBundleIdentifier") != config.identifier
            or info.get("CFBundleExecutable") != config.package_id
            or info.get("CFBundleShortVersionString") != version
            or manifest.get("package_id") != config.package_id or manifest.get("version") != version
            or manifest.get("mode") != config.mode or manifest.get("platform") != "macos"
            or manifest.get("arch") != platform.machine()
            or manifest.get("installation", {}).get("format") not in ("app", "dmg")):
        raise OSError("Incorrect application identity or version")


def developer(app):
    subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", app], check=True, timeout=120)
    result = subprocess.run(["/usr/bin/codesign", "-dv", "--verbose=4", app],
                            check=True, capture_output=True, text=True, timeout=30)
    match = re.search(r"^TeamIdentifier=([A-Z0-9]{10})$", result.stderr, re.MULTILINE)
    if not match:
        raise OSError("A valid signing team is required")
    return match[1]


def replace_app(current, candidate):
    backup = current.with_name(current.name + ".previous")
    if backup.exists() or backup.is_symlink():
        raise OSError("Existing rollback copy requires attention")
    current.rename(backup)
    try:
        candidate.rename(current)
    except BaseException:
        backup.rename(current)
        raise
    # Cleanup failure must not report a failed update after the replacement was published.
    shutil.rmtree(backup, ignore_errors=True)


def macos_install(config, archive, release):
    current = config.root.parents[3]
    if current.suffix != ".app" or current.parent not in (Path.home() / "Applications", Path("/Applications")):
        raise OSError("Move the app to a writable Applications directory")
    try:
        verify_metadata(current, config, config.version)
        team = developer(current)
        with TemporaryDirectory(prefix=".serpens-update-", dir=current.parent) as folder:
            candidate = extract_app(archive, Path(folder))
            verify_metadata(candidate, config, release.version)
            if developer(candidate) != team:
                raise OSError("Update signing team mismatch")
            subprocess.run(["/usr/sbin/spctl", "--assess", "--type", "execute", candidate], check=True, timeout=120)
            subprocess.run([candidate / "Contents/MacOS" / config.package_id, "--doctor"],
                           check=True, timeout=60, capture_output=True)
            replace_app(current, candidate)
    except (BadZipFile, ValueError, TypeError, AttributeError, plistlib.InvalidFileException,
            subprocess.SubprocessError, RuntimeError) as error:
        raise OSError("macOS update validation failed") from error
    try:
        archive.unlink(missing_ok=True)
    except OSError:
        pass
