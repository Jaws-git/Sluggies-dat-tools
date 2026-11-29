"""The Windows "Open" and "Save As" dialogs (comdlg32 ``GetOpenFileNameW`` / ``GetSaveFileNameW``) through ctypes.

The GUI uses it instead of Dear PyGui's built-in file dialog on Windows: it is
the dialog users know, and Explorer sorts names numerically, so the model
folders list as 1, 2, ..., 10 instead of 1, 10, 100, 2. Dear PyGui's dialog
stays the fallback: on other systems, when ``SLUGGIES_NATIVE_DIALOG=0`` is set,
and when the native dialog fails to open.

``ask_open_files`` blocks until the dialog closes, so the GUI calls it on a
worker thread. With the GUI window as owner the dialog is modal to it, and
the GUI keeps rendering underneath.
"""

import ctypes
import os
import platform
from ctypes import wintypes

_OFN_OVERWRITEPROMPT = 0x00000002   # "Save As": asks before replacing an existing file
_OFN_NOCHANGEDIR = 0x00000008       # the dialog must not move the process's working directory
_OFN_ALLOWMULTISELECT = 0x00000200
_OFN_PATHMUSTEXIST = 0x00000800
_OFN_FILEMUSTEXIST = 0x00001000
_OFN_EXPLORER = 0x00080000
_BUFFER_CHARS = 1 << 16             # room for a long multi-selection


class NativeDialogError(Exception):
    """The native dialog could not be shown; use the fallback."""


def enabled(env=None, system=None) -> bool:
    """True when the native dialog should be tried (Windows, not switched off)."""
    env = os.environ if env is None else env
    system = platform.system() if system is None else system
    return system == 'Windows' and env.get('SLUGGIES_NATIVE_DIALOG', '1').strip() not in ('0', 'false', 'no', 'off')


def filter_string(filters) -> str:
    """``[('Sluggie files', '*.sluggie'), ...]`` -> the double-NUL-terminated filter list."""
    return ''.join(f'{label} ({pattern})\0{pattern}\0' for label, pattern in filters) + '\0'


def parse_selection(raw: str) -> list:
    """The file buffer after OK -> full paths. One file: its full path. Several (Explorer style): the
    directory, then the bare names, NUL-separated, ending in an empty string."""
    parts = []
    for part in raw.split('\0'):
        if not part:
            break
        parts.append(part)
    if len(parts) <= 1:
        return parts
    folder, names = parts[0], parts[1:]
    return [os.path.join(folder, name) for name in names]


class _OPENFILENAMEW(ctypes.Structure):
    _fields_ = [
        ('lStructSize', wintypes.DWORD),
        ('hwndOwner', wintypes.HWND),
        ('hInstance', wintypes.HINSTANCE),
        ('lpstrFilter', ctypes.c_void_p),
        ('lpstrCustomFilter', wintypes.LPWSTR),
        ('nMaxCustFilter', wintypes.DWORD),
        ('nFilterIndex', wintypes.DWORD),
        ('lpstrFile', ctypes.c_void_p),
        ('nMaxFile', wintypes.DWORD),
        ('lpstrFileTitle', wintypes.LPWSTR),
        ('nMaxFileTitle', wintypes.DWORD),
        ('lpstrInitialDir', wintypes.LPCWSTR),
        ('lpstrTitle', wintypes.LPCWSTR),
        ('Flags', wintypes.DWORD),
        ('nFileOffset', wintypes.WORD),
        ('nFileExtension', wintypes.WORD),
        ('lpstrDefExt', wintypes.LPCWSTR),
        ('lCustData', wintypes.LPARAM),
        ('lpfnHook', ctypes.c_void_p),
        ('lpTemplateName', wintypes.LPCWSTR),
        ('pvReserved', ctypes.c_void_p),
        ('dwReserved', wintypes.DWORD),
        ('FlagsEx', wintypes.DWORD),
    ]


def find_owner_window(title: str):
    """This process's top-level window with ``title`` (the GUI viewport), or None."""
    # Every top-level window is asked, not FindWindowW(None, title): that returns one window, and with a
    # second window of the same title (another copy of the GUI) it can be the other process's.
    try:
        user32 = ctypes.WinDLL('user32', use_last_error=True)
        enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows.restype = wintypes.BOOL
        user32.EnumWindows.argtypes = (enum_proc, wintypes.LPARAM)
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
        user32.GetWindowTextLengthW.restype = ctypes.c_int
        user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
        user32.GetWindowTextW.restype = ctypes.c_int
        user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        own_pid = os.getpid()
        found = []

        def visit(hwnd, _lparam):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value != own_pid:
                return True
            buffer = ctypes.create_unicode_buffer(user32.GetWindowTextLengthW(hwnd) + 1)
            user32.GetWindowTextW(hwnd, buffer, len(buffer))
            if buffer.value != title:
                return True
            found.append(hwnd)
            return False                                          # stop: this is the window

        user32.EnumWindows(enum_proc(visit), 0)
        return found[0] if found else None
    except (OSError, AttributeError):
        return None


class _MONITORINFO(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.DWORD), ('rcMonitor', wintypes.RECT), ('rcWork', wintypes.RECT),
                ('dwFlags', wintypes.DWORD)]


def room_below(hwnd):
    """Pixels between the bottom of window ``hwnd`` and the bottom of its monitor's work area (above the
    taskbar), so the window can grow down that far. None when it is maximized or minimized (no growing then),
    or the size cannot be read."""
    _MONITOR_DEFAULTTONEAREST = 2
    try:
        user32 = ctypes.WinDLL('user32', use_last_error=True)
        user32.IsZoomed.argtypes = user32.IsIconic.argtypes = (wintypes.HWND,)
        if user32.IsZoomed(hwnd) or user32.IsIconic(hwnd):
            return None
        rect = wintypes.RECT()
        user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return None
        user32.MonitorFromWindow.restype = wintypes.HMONITOR
        user32.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
        monitor = user32.MonitorFromWindow(hwnd, _MONITOR_DEFAULTTONEAREST)
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(info)
        user32.GetMonitorInfoW.argtypes = (wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO))
        if not monitor or not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return None
        return max(0, info.rcWork.bottom - rect.bottom)
    except (OSError, AttributeError):
        return None


def ask_open_files(title: str, initial_dir: str, filters, multi: bool = False, owner=None,
                   save: bool = False, default_ext: str | None = None, default_name: str | None = None):
    """Show the dialog. Returns the chosen paths (a list, one entry unless ``multi``), or None when
    the user cancels. Raises NativeDialogError when the dialog cannot be shown. ``save``: the "Save As"
    dialog instead (the file need not exist, overwriting asks first; ``default_ext`` without the dot is
    appended to a name typed without one). ``default_name``: the file name filled in."""
    try:
        comdlg32 = ctypes.WinDLL('comdlg32')
        ole32 = ctypes.WinDLL('ole32')
    except (OSError, AttributeError) as exc:
        raise NativeDialogError(f'comdlg32 not available: {exc}') from exc
    # The Explorer-style dialog hosts shell COM objects: give this (worker) thread an apartment.
    initialized = ole32.CoInitializeEx(None, 0x2) in (0, 1)       # COINIT_APARTMENTTHREADED; S_OK / S_FALSE
    try:
        filter_buffer = ctypes.create_unicode_buffer(filter_string(filters))
        file_buffer = ctypes.create_unicode_buffer(default_name or '', _BUFFER_CHARS)
        ofn = _OPENFILENAMEW()
        ofn.lStructSize = ctypes.sizeof(ofn)
        ofn.hwndOwner = owner
        ofn.lpstrFilter = ctypes.addressof(filter_buffer)
        ofn.nFilterIndex = 1
        ofn.lpstrFile = ctypes.addressof(file_buffer)
        ofn.nMaxFile = _BUFFER_CHARS
        ofn.lpstrInitialDir = initial_dir if initial_dir and os.path.isdir(initial_dir) else None
        ofn.lpstrTitle = title
        if save:
            ofn.Flags = _OFN_EXPLORER | _OFN_OVERWRITEPROMPT | _OFN_PATHMUSTEXIST | _OFN_NOCHANGEDIR
            ofn.lpstrDefExt = default_ext
            show = comdlg32.GetSaveFileNameW
        else:
            ofn.Flags = (_OFN_EXPLORER | _OFN_FILEMUSTEXIST | _OFN_PATHMUSTEXIST | _OFN_NOCHANGEDIR
                         | (_OFN_ALLOWMULTISELECT if multi else 0))
            show = comdlg32.GetOpenFileNameW
        if show(ctypes.byref(ofn)):
            return parse_selection(ctypes.wstring_at(ctypes.addressof(file_buffer), _BUFFER_CHARS))
        error = comdlg32.CommDlgExtendedError()
        if error:
            raise NativeDialogError(f'GetOpenFileNameW failed (CommDlgExtendedError 0x{error:04X})')
        return None
    finally:
        if initialized:
            ole32.CoUninitialize()


class _BROWSEINFOW(ctypes.Structure):
    _fields_ = [
        ('hwndOwner', wintypes.HWND),
        ('pidlRoot', ctypes.c_void_p),
        ('pszDisplayName', wintypes.LPWSTR),
        ('lpszTitle', wintypes.LPCWSTR),
        ('ulFlags', wintypes.UINT),
        ('lpfn', ctypes.c_void_p),
        ('lParam', wintypes.LPARAM),
        ('iImage', ctypes.c_int),
    ]


_BIF_RETURNONLYFSDIRS = 0x0001
_BIF_EDITBOX = 0x0010
_BIF_NEWDIALOGSTYLE = 0x0040
_BFFM_INITIALIZED = 1
_BFFM_SETSELECTIONW = 0x0400 + 103
_MAX_PATH_CHARS = 32768


def ask_folder(title: str, initial_dir: str | None = None, owner=None):
    """The Windows "Browse For Folder" dialog (``SHBrowseForFolderW``). Returns the chosen folder, or None when
    the user cancels. Raises NativeDialogError when the dialog cannot be shown. Blocks: call it on a worker
    thread, like ``ask_open_files``."""
    try:
        shell32 = ctypes.WinDLL('shell32')
        ole32 = ctypes.WinDLL('ole32')
        user32 = ctypes.WinDLL('user32')
    except (OSError, AttributeError) as exc:
        raise NativeDialogError(f'shell32 not available: {exc}') from exc
    shell32.SHBrowseForFolderW.restype = ctypes.c_void_p
    shell32.SHBrowseForFolderW.argtypes = (ctypes.POINTER(_BROWSEINFOW),)
    shell32.SHGetPathFromIDListEx.restype = wintypes.BOOL
    shell32.SHGetPathFromIDListEx.argtypes = (ctypes.c_void_p, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD)
    ole32.CoTaskMemFree.argtypes = (ctypes.c_void_p,)
    user32.SendMessageW.restype = wintypes.LPARAM
    user32.SendMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    # BIF_NEWDIALOGSTYLE needs OLE on this (worker) thread.
    initialized = ole32.OleInitialize(None) in (0, 1)
    try:
        start = initial_dir if initial_dir and os.path.isdir(initial_dir) else None
        start_buffer = ctypes.create_unicode_buffer(start or '')
        callback_type = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HWND, wintypes.UINT, wintypes.LPARAM,
                                           wintypes.LPARAM)

        def on_event(hwnd, message, _lparam, _data):
            if message == _BFFM_INITIALIZED and start:
                user32.SendMessageW(hwnd, _BFFM_SETSELECTIONW, 1, ctypes.addressof(start_buffer))
            return 0

        callback = callback_type(on_event)
        display = ctypes.create_unicode_buffer(_MAX_PATH_CHARS)
        info = _BROWSEINFOW()
        info.hwndOwner = owner
        info.pszDisplayName = ctypes.cast(display, wintypes.LPWSTR)
        info.lpszTitle = title
        info.ulFlags = _BIF_RETURNONLYFSDIRS | _BIF_NEWDIALOGSTYLE | _BIF_EDITBOX
        info.lpfn = ctypes.cast(callback, ctypes.c_void_p)
        pidl = shell32.SHBrowseForFolderW(ctypes.byref(info))
        if not pidl:
            return None
        try:
            path = ctypes.create_unicode_buffer(_MAX_PATH_CHARS)
            if not shell32.SHGetPathFromIDListEx(pidl, path, _MAX_PATH_CHARS, 0):
                return None                                   # a virtual folder (no file system path)
            return path.value
        finally:
            ole32.CoTaskMemFree(pidl)
    finally:
        if initialized:
            ole32.OleUninitialize()
