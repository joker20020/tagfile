"""GTK 4 file dialogs for Serpens command workers on Linux."""

from collections.abc import Callable
from concurrent.futures import Future, wait
from pathlib import Path
from threading import Event, current_thread, main_thread


def _local_path(file) -> Path:
    path = file.get_path()
    if path is None:
        raise ValueError("请选择本地文件或文件夹。")
    return Path(path)


def _choose(
    method: str,
    title: str,
    check_cancelled: Callable[[], None] | None,
    *,
    multiple: bool = False,
) -> tuple[Path, ...]:
    if current_thread() is main_thread():
        raise RuntimeError("Call the Linux picker from a Serpens command worker.")

    import gi

    gi.require_version("Gtk", "4.0")
    from gi.repository import Gio, GLib, Gtk

    result = Future()
    abandoned = Event()
    cancellable = Gio.Cancellable()

    def completed(dialog, response, *_):
        try:
            selection = getattr(dialog, f"{method}_finish")(response)
            if multiple:
                paths = tuple(_local_path(selection.get_item(i)) for i in range(selection.get_n_items()))
            else:
                paths = (_local_path(selection),)
        except GLib.Error as error:
            if error.matches(Gtk.DialogError.quark(), Gtk.DialogError.DISMISSED):
                result.set_result(())
            else:
                result.set_exception(error)
        except Exception as error:
            result.set_exception(error)
        else:
            result.set_result(paths)

    def show():
        if abandoned.is_set():
            return False
        try:
            if not Gtk.init_check():
                raise RuntimeError("GTK could not open a desktop display.")
            windows = [window for window in Gtk.Window.list_toplevels() if window.get_visible()]
            parent = next((window for window in windows if window.is_active()), windows[0] if windows else None)
            dialog = Gtk.FileDialog(title=title, modal=True)
            getattr(dialog, method)(parent, cancellable, completed, None)
        except Exception as error:
            result.set_exception(error)
        return False

    if check_cancelled is not None:
        check_cancelled()
    GLib.idle_add(show)
    if check_cancelled is not None:
        try:
            while not result.done():
                wait((result,), timeout=0.05)
                check_cancelled()
        except Exception:
            abandoned.set()
            # GTK 4.14 closes the dialog inside the cancellable signal handler.
            GLib.idle_add(cancellable.cancel)
            raise
    return result.result()


def choose_folder(*, check_cancelled: Callable[[], None] | None = None) -> Path | None:
    """Return the selected workspace folder or None when dismissed."""
    paths = _choose("select_folder", "选择 Tagfile 工作空间", check_cancelled)
    return paths[0] if paths else None


def choose_file(*, check_cancelled: Callable[[], None] | None = None) -> Path | None:
    """Return the selected local file or None when dismissed."""
    paths = _choose("open", "选择外部文件", check_cancelled)
    return paths[0] if paths else None


def choose_folders(*, check_cancelled: Callable[[], None] | None = None) -> tuple[Path, ...]:
    """Return all selected local folders, or an empty tuple when dismissed."""
    return _choose("select_multiple_folders", "选择 Tagfile 工作空间", check_cancelled, multiple=True)
