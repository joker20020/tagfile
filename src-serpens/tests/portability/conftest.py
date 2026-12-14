from contextlib import contextmanager
import json
from pathlib import Path
import platform
import subprocess
import sys

import pytest
from serpens.config import ProjectConfig


def pytest_addoption(parser):
    native = parser.getgroup("Tagfile Ubuntu portability")
    native.addoption("--desktop", choices=("wayland", "x11"))
    native.addoption("--ipc-mode", choices=("brownfield", "isolation"))
    native.addoption("--acceptance-report", type=Path)
    native.addoption("--portability-installed", type=Path, help="Installed launcher, such as /usr/bin/tagfile")
    native.addoption("--portability-interactive", action="store_true", help="Exercise GTK dialogs with an operator")


@pytest.fixture
def native(request):
    desktop = request.config.getoption("--desktop")
    mode = request.config.getoption("--ipc-mode")
    if desktop is None and mode is None:
        pytest.skip("Select --desktop=wayland|x11 and --ipc-mode=brownfield|isolation.")
    if desktop is None or mode is None:
        pytest.fail("Select both --desktop and --ipc-mode.")

    project = Path(__file__).resolve().parents[2]
    result = {
        "test": request.node.name, "requested_desktop": desktop, "requested_mode": mode,
        "machine": platform.machine(), "platform": sys.platform, "python": platform.python_version(),
        "status": "pending",
    }
    request.node.portability_result = result
    try:
        checkout = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=project, capture_output=True, check=True, text=True, timeout=5,
        )
        result["source_revision"] = checkout.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        result["source_revision"] = None
    if sys.platform != "linux":
        pytest.fail("This native acceptance test requires Ubuntu 24.04 x86_64.")
    release = platform.freedesktop_os_release()
    result.update(distribution=release.get("ID"), distribution_version=release.get("VERSION_ID"))
    if (release.get("ID"), release.get("VERSION_ID"), platform.machine()) != ("ubuntu", "24.04", "x86_64"):
        pytest.fail("This native acceptance test requires Ubuntu 24.04 x86_64.")
    if sys.version_info[:2] != (3, 12):
        pytest.fail("Use Ubuntu's Python 3.12 with the platform GI bindings.")

    from serpens.host.linux import LinuxApp

    @contextmanager
    def open_host(app, profile, *, visible=False):
        app._bind_desktop(ProjectConfig.load(project, mode=mode))
        host = LinuxApp(project, profile, mode, commands=app.commands, topics=app.topics, visible=visible)
        try:
            with host:
                assert host.actual_desktop == desktop, (
                    f"GTK opened {host.actual_desktop!r} instead of {desktop!r}."
                )
                assert host.mode == mode
                assert host.engine_version
                yield host
        finally:
            result.update(actual_desktop=host.actual_desktop, actual_mode=host.mode, webkitgtk=host.engine_version)

    return open_host, result


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item):
    report = (yield).get_result()
    result = getattr(item, "portability_result", None)
    if result is None:
        return
    if report.failed:
        result["status"] = "failed"
        result["failure_phase"] = report.when
        result["failure"] = str(report.longrepr.reprcrash.message) if hasattr(report.longrepr, "reprcrash") else "Failed"
    elif report.when == "call" and report.passed:
        result["status"] = "passed"
    if report.when == "teardown":
        path = item.config.getoption("--acceptance-report")
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as output:
                output.write(json.dumps(result, ensure_ascii=False) + "\n")
