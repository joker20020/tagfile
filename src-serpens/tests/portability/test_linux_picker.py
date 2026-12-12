from concurrent.futures import CancelledError, ThreadPoolExecutor
from pathlib import Path
from queue import Queue
import sys
from threading import Event
from types import SimpleNamespace

import pytest


@pytest.fixture
def gtk_picker(monkeypatch):
    """Use a fake GIO boundary on hosts without GI or a desktop session."""
    pending = Queue()
    opened = []
    cancelled = []

    class DialogError(OSError):
        def matches(self, domain, code):
            return self.args == (domain, code)

    class Dialog:
        def __init__(self, **properties):
            self.properties = properties

        def __getattr__(self, method):
            if method.endswith("_finish"):
                def finish(result):
                    if isinstance(result, Exception):
                        raise result
                    return result
                return finish

            def show(parent, cancellable, callback, _):
                opened.append((method, parent, lambda result: callback(self, result, None)))
            return show

    parent = SimpleNamespace(is_active=lambda: True, get_visible=lambda: True)
    gtk = SimpleNamespace(
        init_check=lambda: True, FileDialog=Dialog,
        Window=SimpleNamespace(list_toplevels=lambda: [parent]),
        DialogError=SimpleNamespace(quark=lambda: 42, CANCELLED=1, DISMISSED=2),
    )
    glib = SimpleNamespace(idle_add=pending.put, Error=DialogError)
    gio = SimpleNamespace(Cancellable=lambda: SimpleNamespace(cancel=lambda: cancelled.append(True)))
    monkeypatch.setitem(sys.modules, "gi", SimpleNamespace(require_version=lambda *_: None))
    monkeypatch.setitem(sys.modules, "gi.repository", SimpleNamespace(Gtk=gtk, Gio=gio, GLib=glib))
    return SimpleNamespace(pending=pending, opened=opened, cancelled=cancelled, parent=parent, error=DialogError)


@pytest.mark.parametrize(
    ("picker", "method", "paths", "expected"),
    [
        ("choose_file", "open", ("/tmp/外部 文件.txt",), Path("/tmp/外部 文件.txt")),
        ("choose_folder", "select_folder", ("/tmp/照片 2026",), Path("/tmp/照片 2026")),
        ("choose_folders", "select_multiple_folders", ("/tmp/照片 2026", "/tmp/照片 2027"),
         (Path("/tmp/照片 2026"), Path("/tmp/照片 2027"))),
    ],
)
def test_picker_returns_native_paths(gtk_picker, picker, method, paths, expected):
    from tagfile.platform import linux

    files = [SimpleNamespace(get_path=lambda path=path: path) for path in paths]
    response = files[0] if len(files) == 1 else SimpleNamespace(
        get_n_items=lambda: len(files), get_item=files.__getitem__,
    )
    with ThreadPoolExecutor() as pool:
        result = pool.submit(getattr(linux, picker))
        gtk_picker.pending.get(timeout=3)()
        actual_method, parent, respond = gtk_picker.opened[0]
        respond(response)
        assert result.result(timeout=3) == expected
    assert actual_method == method
    assert parent is gtk_picker.parent


@pytest.mark.parametrize(("picker", "expected"), [("choose_folder", None), ("choose_folders", ())])
def test_picker_dismissal_returns_no_path(gtk_picker, picker, expected):
    from tagfile.platform import linux

    with ThreadPoolExecutor() as pool:
        result = pool.submit(getattr(linux, picker))
        gtk_picker.pending.get(timeout=3)()
        gtk_picker.opened[0][2](gtk_picker.error(42, 2))
        assert result.result(timeout=3) == expected


def test_retired_document_releases_command_worker_and_schedules_gtk_close(gtk_picker):
    from tagfile.platform.linux import choose_folder

    retired = Event()

    def check_cancelled():
        if retired.is_set():
            raise CancelledError

    with ThreadPoolExecutor() as pool:
        result = pool.submit(choose_folder, check_cancelled=check_cancelled)
        gtk_picker.pending.get(timeout=3)()
        assert gtk_picker.opened
        retired.set()
        with pytest.raises(CancelledError):
            result.result(timeout=3)
        assert not gtk_picker.cancelled
        gtk_picker.pending.get(timeout=3)()
    assert gtk_picker.cancelled == [True]


def test_picker_rejects_remote_locations(gtk_picker):
    from tagfile.platform.linux import choose_folder

    with ThreadPoolExecutor() as pool:
        result = pool.submit(choose_folder)
        gtk_picker.pending.get(timeout=3)()
        gtk_picker.opened[0][2](SimpleNamespace(get_path=lambda: None))
        with pytest.raises(ValueError, match="本地"):
            result.result(timeout=3)
