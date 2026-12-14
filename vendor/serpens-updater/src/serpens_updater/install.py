"""Hand a verified package to the target platform's installer."""

import os
from pathlib import Path
import re
import subprocess


def windows_install(config, path):
    import winreg

    registration = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{config.package_id}"
    bundle = config.root.parent
    if not re.fullmatch(r"payload-[0-9a-f]{16}", bundle.name):
        raise OSError("Updates require an installed Windows application")
    matches = []
    for hive, scope in ((winreg.HKEY_CURRENT_USER, "currentUser"), (winreg.HKEY_LOCAL_MACHINE, "perMachine")):
        try:
            handle = winreg.OpenKey(hive, registration, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY)
        except FileNotFoundError:
            continue
        with handle as key:
            active = Path(winreg.QueryValueEx(key, "BundleDirectory")[0]).resolve()
            version = winreg.QueryValueEx(key, "DisplayVersion")[0]
            try:
                recorded = winreg.QueryValueEx(key, "InstallScope")[0]
            except FileNotFoundError:
                recorded = "currentUser"  # Older releases installed only under HKCU.
            if active != bundle or version != config.version or recorded != scope:
                raise OSError("This application is no longer the active installation")
            matches.append(scope)
    if len(matches) != 1:
        raise OSError("Expected one active Windows installation")
    scope = matches[0]
    # Machine updates must allow the installer to request interactive elevation.
    flags = ["/S"] if scope == "currentUser" else []
    subprocess.Popen([str(path), *flags, f"/SERPENS-SCOPE={scope}", f"/SERPENS-FROM={bundle.name}",
                      f"/SERPENS-PID={os.getpid()}"], cwd=path.parent)


def linux_install(config, path, release, settings):
    if config.root != Path("/opt") / config.package_id / "app":
        raise OSError("Updates require an installed Debian package")
    if not Path("/usr/bin/pkexec").is_file():
        raise OSError("Install pkexec and use a graphical PolicyKit session")
    system_env = {key: value for key, value in os.environ.items()
                  if key not in ("LD_LIBRARY_PATH", "LD_PRELOAD", "PYTHONPATH", "PYTHONHOME")}
    try:
        details = subprocess.run(
            ["/usr/bin/dpkg-deb", "--show", "--showformat=${Package}\t${Version}\t${Architecture}", str(path)],
            capture_output=True, text=True, env=system_env, timeout=settings.package_check_timeout_seconds,
        )
    except subprocess.TimeoutExpired as error:
        raise OSError("Timed out validating the Debian package") from error
    if details.returncode or details.stdout.strip().split("\t") != [config.package_id, release.version, "amd64"]:
        raise OSError("Debian package identity or version does not match the signed release")

    # Hold a descriptor to the exact process, even if its PID is reused.
    # Older framework versions do not expose project build settings.
    exit_timeout = getattr(getattr(config, "build", None), "update_exit_timeout_ms", 60000)
    parent = os.pidfd_open(os.getpid())
    try:
        helper = Path(__file__).with_name("linux_install.py").read_text(encoding="utf-8")
        with (path.parent / "last-install.log").open("wb") as log:
            subprocess.Popen(
                ["/usr/bin/python3", "-I", "-c", helper, str(parent), config.package_id, config.version,
                 str(path), release.sha256, str(exit_timeout)],
                cwd=path.parent, env=system_env, pass_fds=(parent,), start_new_session=True,
                stdout=log, stderr=subprocess.STDOUT,
            )
    finally:
        os.close(parent)
