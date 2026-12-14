"""Windows file picker using the Shell Common Item Dialog."""

import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
from uuid import UUID


def _guid(value: str):
    return (c.c_ubyte * 16).from_buffer_copy(UUID(value).bytes_le)


def _method(interface, slot, result, *parameters):
    table = c.cast(interface, c.POINTER(c.POINTER(c.c_void_p))).contents
    return c.WINFUNCTYPE(result, c.c_void_p, *parameters)(table[slot])


def _check(result: int) -> None:
    if result < 0:
        raise OSError(f"Windows folder picker failed (HRESULT 0x{result & 0xffffffff:08X})")


def _choose(*, folder: bool) -> Path | None:
    ole = c.WinDLL("ole32")
    ole.CoInitializeEx.argtypes = (c.c_void_p, w.DWORD)
    ole.CoCreateInstance.argtypes = (c.c_void_p, c.c_void_p, w.DWORD, c.c_void_p, c.POINTER(c.c_void_p))
    ole.CoTaskMemFree.argtypes = (c.c_void_p,)
    _check(ole.CoInitializeEx(None, 2))  # COINIT_APARTMENTTHREADED
    dialog, item, name = c.c_void_p(), c.c_void_p(), c.c_void_p()
    try:
        clsid = _guid("dc1c5a9c-e88a-4dde-a5a1-60f82a20aef7")
        iid = _guid("d57c7288-d4ad-4768-be02-9d969532d960")
        _check(ole.CoCreateInstance(c.byref(clsid), None, 1, c.byref(iid), c.byref(dialog)))
        options = w.DWORD()
        # IFileDialog::GetOptions / SetOptions
        _check(_method(dialog, 10, c.c_long, c.POINTER(w.DWORD))(dialog, c.byref(options)))
        pick_folders = (0x20 if folder else 0) | 0x40 | 0x08
        _check(_method(dialog, 9, c.c_long, w.DWORD)(dialog, options.value | pick_folders))
        title = "选择 Tagfile 工作空间" if folder else "选择外部文件"
        _check(_method(dialog, 17, c.c_long, w.LPCWSTR)(dialog, title))
        result = _method(dialog, 3, c.c_long, w.HWND)(dialog, None)  # IModalWindow::Show
        if result & 0xffffffff == 0x800704C7:  # HRESULT_FROM_WIN32(ERROR_CANCELLED)
            return None
        _check(result)
        _check(_method(dialog, 20, c.c_long, c.POINTER(c.c_void_p))(dialog, c.byref(item)))
        # IShellItem::GetDisplayName with SIGDN_FILESYSPATH
        _check(_method(item, 5, c.c_long, w.DWORD, c.POINTER(c.c_void_p))(item, 0x80058000, c.byref(name)))
        return Path(c.wstring_at(name))
    finally:
        if name:
            ole.CoTaskMemFree(name)
        if item:
            _method(item, 2, w.ULONG)(item)
        if dialog:
            _method(dialog, 2, w.ULONG)(dialog)
        ole.CoUninitialize()


def choose_folder() -> Path | None:
    return _choose(folder=True)


def choose_file() -> Path | None:
    return _choose(folder=False)


def minimize_main_window() -> bool:
    """Select only the non-tool Serpens window on the calling GUI thread."""
    from threading import get_native_id
    from serpens.host import win32

    user = c.WinDLL("user32")
    callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    user.EnumThreadWindows.argtypes = (w.DWORD, callback, w.LPARAM)
    user.GetClassNameW.argtypes = (w.HWND, w.LPWSTR, c.c_int)
    targets = []

    @callback
    def find(hwnd, _):
        name = c.create_unicode_buffer(128)
        user.GetClassNameW(hwnd, name, len(name))
        if (name.value == win32.HOST_WINDOW_CLASS and win32.is_visible(hwnd)
                and not win32.get_window_data(hwnd, -20) & 0x80):  # WS_EX_TOOLWINDOW
            targets.append(hwnd)
        return True

    user.EnumThreadWindows(get_native_id(), find, 0)
    if len(targets) != 1:
        return False
    win32.show_window(targets[0], 6)  # SW_MINIMIZE
    return bool(win32.is_minimized(targets[0]))
