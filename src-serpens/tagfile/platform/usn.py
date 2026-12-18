"""Read-only NTFS change hints. No volume administration or privileged file access."""

from contextlib import contextmanager
from dataclasses import dataclass
import logging
import struct
import sys


_QUERY = 0x900F4  # FSCTL_QUERY_USN_JOURNAL
_READ = 0x903AB   # FSCTL_READ_UNPRIVILEGED_USN_JOURNAL
_MAX_BYTES = 64 * 1024 * 1024
_MAX_PARENTS = 65536
_PAGE = 256 * 1024
_V2 = struct.Struct("<IHHQQqqIIIIHH")
_REQUEST = struct.Struct("<qIIQQQ")  # READ_USN_JOURNAL_DATA_V0
# A directory timestamp update alone does not change the set of children.
_DIRECTORY_CHANGES = 0x100 | 0x200 | 0x1000 | 0x2000 | 0x10000 | 0x100000


@dataclass(frozen=True)
class Cursor:
    volume: str
    root: str
    journal: str
    position: int


@contextmanager
def _directory(root):
    # Import lazily so even installations without Win32 ctypes can load Tagfile.
    import ctypes as c
    from ctypes import wintypes as w

    if len(root.drive) != 2 or not root.drive.endswith(":"):
        raise OSError("Not a local drive")
    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.GetDriveTypeW.argtypes = [w.LPCWSTR]
    if kernel.GetDriveTypeW(root.anchor) not in (2, 3):  # removable or fixed
        raise OSError("Unsupported drive type")
    kernel.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    kernel.CreateFileW.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    kernel.GetVolumeInformationByHandleW.argtypes = [
        w.HANDLE, w.LPWSTR, w.DWORD, w.LPDWORD, w.LPDWORD, w.LPDWORD, w.LPWSTR, w.DWORD,
    ]
    kernel.DeviceIoControl.argtypes = [
        w.HANDLE, w.DWORD, w.LPVOID, w.DWORD, w.LPVOID, w.DWORD, w.LPDWORD, w.LPVOID,
    ]
    # Zero desired access, share read/write/delete, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS.
    handle = kernel.CreateFileW(str(root), 0, 7, None, 3, 0x02000000, None)
    if handle == c.c_void_p(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        serial, fs = w.DWORD(), c.create_unicode_buffer(32)
        if not kernel.GetVolumeInformationByHandleW(handle, None, 0, c.byref(serial), None, None, fs, len(fs)):
            raise c.WinError(c.get_last_error())
        if fs.value.upper() != "NTFS":
            raise OSError("Not NTFS")
        output = c.create_string_buffer(_PAGE)

        def control(code, data=b""):
            size = w.DWORD()
            if not kernel.DeviceIoControl(handle, code, data or None, len(data), output,
                                          len(output), c.byref(size), None):
                raise c.WinError(c.get_last_error())
            return output[:size.value]

        yield str(serial.value), control
    finally:
        kernel.CloseHandle(handle)


def _parents(page, start, end, changed):
    """Use parent references only. Windows may omit the entire filename."""
    next_usn, = struct.unpack_from("<q", page)
    if next_usn <= start:
        raise ValueError("USN read made no progress")
    offset = 8
    while offset < len(page):
        length, major, _, _, parent, usn, _, reason, _, _, attributes, _, _ = _V2.unpack_from(page, offset)
        if (major != 2 or length < _V2.size or offset + length > len(page)
                or not start <= usn < next_usn or not parent):
            raise ValueError("Invalid or unsupported USN record")
        if usn < end and (not attributes & 0x10 or reason & _DIRECTORY_CHANGES):
            changed.add(str(parent))
        offset += length
    return next_usn


def _query(root, volume, control):
    identity = root.stat().st_ino
    journal, first, end, lowest = struct.unpack_from("<Qqqq", control(_QUERY))
    if not identity or not journal or end <= 0 or not 0 <= max(first, lowest) <= end:
        raise ValueError("Invalid USN journal")
    return Cursor(volume, str(identity), str(journal), end), max(first, lowest, 1)


def _usable(previous, cursor, first):
    return (previous is not None and previous.volume == cursor.volume and previous.root == cursor.root
            and previous.journal == cursor.journal and first <= previous.position <= cursor.position
            and cursor.position - previous.position <= _MAX_BYTES)


def status(root, previous):
    """Probe the current volume without consuming records or moving the saved checkpoint."""
    if sys.platform != "win32":
        return "unsupported"
    try:
        with _directory(root) as (volume, control):
            cursor, first = _query(root, volume, control)
            # Query access does not guarantee permission to read unprivileged records.
            data = control(_READ, _REQUEST.pack(cursor.position, 0xFFFFFFFF, 0, 0, 0, int(cursor.journal)))
            if len(data) < 8:
                return "unavailable"
            return "enabled" if _usable(previous, cursor, first) else "pending"
    except (OSError, AttributeError, ValueError, struct.error):
        return "unavailable"


def read_changes(root, previous=None, *, cancelled=lambda: False):
    """Return (pre-scan watermark, dirty parent IDs). None means use portable reconciliation."""
    if sys.platform != "win32":
        return None, None
    try:
        with _directory(root) as (volume, control):
            cursor, first = _query(root, volume, control)
            if not _usable(previous, cursor, first):
                return cursor, None
            journal, end = int(cursor.journal), cursor.position
            start = previous.position
            changed = set()
            # Freeze the upper bound before applying changes. Events during indexing
            # must remain available for the next pass, including after a crash.
            while start < end:
                if cancelled():
                    return None, None
                page = control(_READ, _REQUEST.pack(start, 0xFFFFFFFF, 0, 0, 0, journal))
                start = _parents(page, start, end, changed)
                if len(changed) > _MAX_PARENTS:
                    return cursor, None
            return cursor, changed
    except (OSError, AttributeError, ValueError, struct.error) as exc:
        logging.getLogger(__name__).debug("USN unavailable; checking directory timestamps (%s)", exc)
        return None, None
