from concurrent.futures import CancelledError, ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
from threading import Event

import pytest


BUTTON = 'document.querySelector("#choose-folder")'
ACTIVE = 'document.querySelector("#active-folder")?.textContent'


def test_workspace_round_trip_in_webkit(native, request, tmp_path):
    from tagfile.app import create_app

    open_host, result = native
    real_picker = request.config.getoption("--portability-interactive")
    result["picker"] = "operator" if real_picker else "fixture"
    first, second = (tmp_path / name for name in ("照片 2026", "照片 2027"))
    for index, folder in enumerate((first, second)):
        folder.mkdir()
        (folder / "same.txt").write_text(f"fixture-{index}", encoding="utf-8")
    choices = iter((first, second, None))
    options = {} if real_picker else {"pick_folder": lambda: next(choices)}
    profile = tmp_path / "profile"
    device = tmp_path / "device"

    def show_folder(host, folder, *, choose=False):
        main = host.windows["main"]
        if choose:
            if real_picker:
                action = f"select {folder}" if folder is not None else "cancel the chooser"
                print(f"GTK dialog: {action}", flush=True)
            main.evaluate(f"{BUTTON}.click(); null")
        if folder is not None:
            host.wait(lambda: main.evaluate(f"{ACTIVE} === {json.dumps(str(folder))}"),
                      "workspace visible", timeout=120 if real_picker else 12)
        host.wait(lambda: main.evaluate(f"!{BUTTON}.disabled"),
                  "workspace listing or cancellation", timeout=120 if real_picker else 12)

    with open_host(create_app(device_dir=device, **options), profile, visible=real_picker) as host:
        main = host.windows["main"]
        host.wait(lambda: main.evaluate(f"Boolean({BUTTON} && !{BUTTON}.disabled)"), "Vue startup")
        show_folder(host, first, choose=True)
        assert main.evaluate('document.querySelector(".entries").textContent.includes("same.txt")')
        main.evaluate('document.querySelector(".entry-button").click(); null')
        main.evaluate('document.querySelector(\'[data-pane="left"] [aria-label="条目详情"]\').click(); null')
        host.wait(lambda: main.evaluate('Boolean(document.querySelector(\'.details input[aria-label="新标签"]\'))'), "entry inspector")
        main.evaluate("""
            const input = document.querySelector('.details input[aria-label="新标签"]');
            input.value = "Ubuntu样本";
            input.dispatchEvent(new Event("input", { bubbles: true }));
            input.form.requestSubmit(); null
        """)
        host.wait(lambda: main.evaluate('document.querySelector(".entries").textContent.includes("Ubuntu样本")'),
                  "tag saved")
        main.evaluate('document.querySelector(\'.entry-panel [aria-label="关闭底部面板"]\').click(); null')
        show_folder(host, second, choose=True)
        assert not main.evaluate('document.querySelector(".entries").textContent.includes("Ubuntu样本")')
        show_folder(host, None, choose=True)
        assert main.evaluate(f"{ACTIVE} === {json.dumps(str(second))}")
        main.evaluate('document.querySelector(".workspace-picker").dispatchEvent(new KeyboardEvent("keydown", {key:"Enter", bubbles:true})); null')
        host.wait(lambda: main.evaluate('''Boolean([...document.querySelectorAll(".workspace-options [role=option]")]
                    .find(item => item.getClientRects().length && item.textContent.trim() === %s))''' % json.dumps(first.name)),
                  "workspace options")
        main.evaluate('''[...document.querySelectorAll(".workspace-options [role=option]")]
                    .find(item => item.textContent.trim() === %s).click(); null''' % json.dumps(first.name))
        show_folder(host, first)

    with open_host(create_app(device_dir=device, **options), profile, visible=real_picker) as host:
        show_folder(host, first)
        assert host.windows["main"].evaluate(
            'document.querySelector(".entries").textContent.includes("Ubuntu样本")'
        )


def test_native_multi_folder_dialog(native, request, tmp_path):
    from tagfile.app import create_app
    from tagfile.platform.linux import choose_folders

    open_host, result = native
    interactive = request.config.getoption("--portability-interactive")
    result["picker"] = "operator" if interactive else "gtk-cancellable"
    app = create_app(device_dir=tmp_path / "device")
    retired = Event()

    def check_cancelled():
        if retired.is_set():
            raise CancelledError

    folders = {tmp_path / "照片 2026", tmp_path / "照片 2027"}
    if interactive:
        for folder in folders:
            folder.mkdir()
        print(f"GTK dialog: go to {tmp_path}, select both 照片 folders, then confirm.", flush=True)
    with open_host(app, tmp_path / "profile", visible=interactive) as host, ThreadPoolExecutor() as pool:
        pending = pool.submit(choose_folders, check_cancelled=check_cancelled)

        def cancel():
            retired.set()
            return False

        try:
            if interactive:
                host.wait(pending.done, "GTK multiple folder selection", timeout=120)
                assert set(pending.result()) == folders
            else:
                host.GLib.timeout_add(750, cancel)
                host.wait(pending.done, "retired GTK command worker", timeout=5)
                with pytest.raises(CancelledError):
                    pending.result()
        finally:
            retired.set()
        assert host.windows["main"].evaluate('Boolean(document.querySelector("#choose-folder"))')


def test_installed_launcher_reports_actual_display_and_engine(native, request, tmp_path):
    _, result = native
    launcher = request.config.getoption("--portability-installed")
    if launcher is None:
        pytest.skip("Pass --portability-installed=/usr/bin/tagfile after installing the selected deb.")
    assert launcher.is_file()
    report = tmp_path / "installed.json"
    command = [str(launcher), "--verify", "--report", str(report)]
    subprocess.run(command, check=True, timeout=45, cwd=tmp_path, env={
        **os.environ, "XDG_DATA_HOME": str(tmp_path / "data"),
        "XDG_CACHE_HOME": str(tmp_path / "cache"), "PYTHONPATH": "",
    })
    evidence = json.loads(report.read_text(encoding="utf-8"))
    result.update(
        actual_desktop=evidence["desktop"], actual_mode=evidence["mode"], webkitgtk=evidence["engine"],
        manifest_sha256=evidence["manifest_sha256"], installed_python=evidence["python"],
        installed_checks=evidence["checks"],
    )
    assert evidence["status"] == "passed"
    assert evidence["desktop"] == result["requested_desktop"]
    assert evidence["mode"] == result["requested_mode"]
    assert Path(evidence["python"]).is_relative_to("/opt/tagfile")
    assert evidence["engine"]
    assert evidence["checks"]["vue_mounted"] and evidence["checks"]["bridge_ready"]
