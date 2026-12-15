"""Dolphin RAM access (Windows): the running game's memory, read and written through the Dolphin process.

MEM1 is found by its content, the disc magic word that the IPL copies to 0x80000018 (Wii) or 0x8000001C
(GameCube), not by its size, so it also works with Dolphin's "Emulated Memory Size Override" (which
dolphin-memory-engine 1.3.x does not). Addresses are console addresses (0x80000000.. MEM1, 0x90000000.. MEM2).
On other systems it re-exports dolphin_memory_engine when that is installed; without it ``hook`` finds nothing.

``hook()`` looks for a Dolphin with a running game (again after the game was closed), ``is_hooked()`` tells
whether one was found, ``pid()`` which process, ``sizes()`` the MEM1 / MEM2 sizes. Reads and writes raise
``RuntimeError`` when the address is outside the emulated memory or the process is gone.
"""

import sys

if sys.platform != "win32":
    try:
        from dolphin_memory_engine import (  # noqa: F401
            hook,
            un_hook,
            is_hooked,
            read_byte,
            read_word,
            read_bytes,
            write_byte,
            write_word,
            write_bytes,
        )
    except ImportError:
        def hook():
            pass

        def un_hook():
            pass

        def is_hooked():
            return False

        def read_bytes(console_address, size):
            raise RuntimeError("Dolphin RAM access needs Windows (or dolphin_memory_engine)")

        def write_bytes(console_address, data):
            raise RuntimeError("Dolphin RAM access needs Windows (or dolphin_memory_engine)")

        def read_byte(console_address):
            return read_bytes(console_address, 1)[0]

        def read_word(console_address):
            return int.from_bytes(read_bytes(console_address, 4), "big")

        def write_byte(console_address, value):
            write_bytes(console_address, bytes([value & 0xFF]))

        def write_word(console_address, value):
            write_bytes(console_address, (value & 0xFFFFFFFF).to_bytes(4, "big"))

    def pid():
        return 0

    def sizes():
        return 0, 0
else:
    import ctypes
    import os
    import struct
    from ctypes import wintypes

    MEM1_START = 0x80000000
    MEM2_START = 0x90000000
    # Stock MEM1 is 24 MiB (mapped as 32 MiB); the override allows up to 64 MiB.
    MEM1_MIN_REGION = 0x1800000
    MEM1_MAX_REGION = 0x4000000
    # Dolphin maps MEM2 0x10000000 bytes after MEM1, in both its physical and
    # its fastmem (logical) views.
    MEM2_DISTANCE = MEM2_START - MEM1_START
    MEM2_MIN_REGION = 0x4000000  # stock MEM2 is 64 MiB; the override allows up to 128 MiB
    WII_MAGIC = b"\x5D\x1C\x9E\xA3"  # at 0x80000018
    GC_MAGIC = b"\xC2\x33\x9F\x3D"  # at 0x8000001C

    PROCESS_QUERY_INFORMATION = 0x0400
    PROCESS_VM_OPERATION = 0x0008
    PROCESS_VM_READ = 0x0010
    PROCESS_VM_WRITE = 0x0020
    TH32CS_SNAPPROCESS = 0x00000002
    MEM_COMMIT = 0x1000
    MEM_MAPPED = 0x40000
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    if ctypes.sizeof(ctypes.c_void_p) == 8:

        class MEMORY_BASIC_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BaseAddress", ctypes.c_void_p),
                ("AllocationBase", ctypes.c_void_p),
                ("AllocationProtect", wintypes.DWORD),
                ("PartitionId", wintypes.WORD),
                ("RegionSize", ctypes.c_size_t),
                ("State", wintypes.DWORD),
                ("Protect", wintypes.DWORD),
                ("Type", wintypes.DWORD),
            ]

    else:

        class MEMORY_BASIC_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BaseAddress", ctypes.c_void_p),
                ("AllocationBase", ctypes.c_void_p),
                ("AllocationProtect", wintypes.DWORD),
                ("RegionSize", ctypes.c_size_t),
                ("State", wintypes.DWORD),
                ("Protect", wintypes.DWORD),
                ("Type", wintypes.DWORD),
            ]

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    _k32.Process32FirstW.restype = wintypes.BOOL
    _k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    _k32.Process32NextW.restype = wintypes.BOOL
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.CloseHandle.restype = wintypes.BOOL
    _k32.VirtualQueryEx.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        ctypes.POINTER(MEMORY_BASIC_INFORMATION),
        ctypes.c_size_t,
    ]
    _k32.VirtualQueryEx.restype = ctypes.c_size_t
    _k32.ReadProcessMemory.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    _k32.ReadProcessMemory.restype = wintypes.BOOL
    _k32.WriteProcessMemory.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    _k32.WriteProcessMemory.restype = wintypes.BOOL

    # Current hook: process handle, MEM1 base/size, MEM2 base/size (host side).
    _state = {
        "handle": None,
        "pid": 0,
        "mem1": 0,
        "mem1_size": 0,
        "mem2": 0,
        "mem2_size": 0,
    }

    def _dolphin_pids():
        wanted = os.environ.get("DME_DOLPHIN_PROCESS_NAME", "").lower()
        snap = _k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snap or snap == INVALID_HANDLE_VALUE:
            return []
        pids = []
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            ok = _k32.Process32FirstW(snap, ctypes.byref(entry))
            while ok:
                name = entry.szExeFile.lower()
                if wanted:
                    match = name in (wanted, wanted + ".exe")
                else:
                    # Dolphin.exe, DolphinQt2.exe, DolphinWx.exe and custom builds;
                    # processes without emulated RAM are skipped by the scan.
                    match = name.startswith("dolphin") and name.endswith(".exe")
                if match:
                    pids.append(entry.th32ProcessID)
                ok = _k32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            _k32.CloseHandle(snap)
        return pids

    def _read_host(handle, address, size):
        buf = ctypes.create_string_buffer(size)
        done = ctypes.c_size_t(0)
        ok = _k32.ReadProcessMemory(handle, address, buf, size, ctypes.byref(done))
        if not ok or done.value != size:
            return None
        return buf.raw

    def _region(handle, address):
        info = MEMORY_BASIC_INFORMATION()
        got = _k32.VirtualQueryEx(
            handle, address, ctypes.byref(info), ctypes.sizeof(info)
        )
        return info if got == ctypes.sizeof(info) else None

    def _is_mem1(handle, base):
        head = _read_host(handle, base, 0x20)
        return head is not None and (
            head[0x18:0x1C] == WII_MAGIC or head[0x1C:0x20] == GC_MAGIC
        )

    def _mapped_size(info):
        if info is None or info.State != MEM_COMMIT or info.Type != MEM_MAPPED:
            return 0
        return info.RegionSize

    def _mem2_size(info, address):
        """The size of the MEM2 view that starts at ``address``, 0 when ``info`` (the region there) is none.

        Dolphin also maps MEM1 on its own, outside the two arenas that hold MEM2 behind it; 0x10000000
        bytes after such a view lies whatever the process put there. A MEM2 view is a mapping of its
        own that begins exactly at ``address`` and is at least the stock size (a stray mapped
        region of another size there is not MEM2: every MEM2 read through it comes back wrong)."""
        size = _mapped_size(info)
        if size < MEM2_MIN_REGION or (info.BaseAddress or 0) != address:
            return 0
        if (info.AllocationBase or 0) != address:
            return 0
        return size

    def _scan(handle):
        """Return (mem1, mem1_size, mem2, mem2_size) or None."""
        fallback = None
        address = 0
        while True:
            info = _region(handle, address)
            if info is None:
                break
            base = info.BaseAddress or 0
            size = info.RegionSize
            if (
                MEM1_MIN_REGION <= _mapped_size(info) <= MEM1_MAX_REGION
                and _is_mem1(handle, base)
            ):
                mem2_at = base + MEM2_DISTANCE
                mem2_size = _mem2_size(_region(handle, mem2_at), mem2_at)
                if mem2_size:
                    return base, size, base + MEM2_DISTANCE, mem2_size
                if fallback is None:  # GameCube game: no MEM2
                    fallback = (base, size, 0, 0)
            address = base + size
            if size == 0 or address >= (1 << (8 * ctypes.sizeof(ctypes.c_void_p))):
                break
        return fallback

    def _close():
        if _state["handle"]:
            _k32.CloseHandle(_state["handle"])
        _state.update(handle=None, pid=0, mem1=0, mem1_size=0, mem2=0, mem2_size=0)

    def hook():
        # Reuse the last hook while the game is still where we found it.
        if _state["handle"] and _is_mem1(_state["handle"], _state["mem1"]):
            return
        _close()
        access = (
            PROCESS_QUERY_INFORMATION
            | PROCESS_VM_OPERATION
            | PROCESS_VM_READ
            | PROCESS_VM_WRITE
        )
        for process in _dolphin_pids():
            handle = _k32.OpenProcess(access, False, process)
            if not handle:
                continue
            found = _scan(handle)
            if found:
                mem1, mem1_size, mem2, mem2_size = found
                _state.update(
                    handle=handle,
                    pid=process,
                    mem1=mem1,
                    mem1_size=mem1_size,
                    mem2=mem2,
                    mem2_size=mem2_size,
                )
                return
            _k32.CloseHandle(handle)

    def un_hook():
        # The handle is kept so the next hook() is instant; hook() re-checks it.
        pass

    def is_hooked():
        return bool(_state["handle"])

    def pid():
        """The hooked Dolphin's process id (0: none)."""
        return _state["pid"]

    def sizes():
        """(MEM1, MEM2) sizes in bytes of the hooked game."""
        return _state["mem1_size"], _state["mem2_size"]

    def _host_address(console_address, size):
        if not _state["handle"]:
            raise RuntimeError(
                "no running game found in Dolphin"
            )
        if MEM1_START <= console_address < MEM2_START:
            offset = console_address - MEM1_START
            base, limit = _state["mem1"], _state["mem1_size"]
        elif console_address >= MEM2_START:
            offset = console_address - MEM2_START
            base, limit = _state["mem2"], _state["mem2_size"]
        else:
            base, limit, offset = 0, 0, 0
        if not base or offset + size > limit:
            raise RuntimeError("Address 0x%08X is not valid" % console_address)
        return base + offset

    def read_bytes(console_address, size):
        data = _read_host(
            _state["handle"], _host_address(console_address, size), size
        )
        if data is None:
            raise RuntimeError("Could not read memory at 0x%08X" % console_address)
        return data

    def write_bytes(console_address, data):
        data = bytes(data)
        host = _host_address(console_address, len(data))
        done = ctypes.c_size_t(0)
        ok = _k32.WriteProcessMemory(
            _state["handle"], host, data, len(data), ctypes.byref(done)
        )
        if not ok or done.value != len(data):
            raise RuntimeError("Could not write memory at 0x%08X" % console_address)

    def read_byte(console_address):
        return read_bytes(console_address, 1)[0]

    def read_word(console_address):
        return struct.unpack(">I", read_bytes(console_address, 4))[0]

    def write_byte(console_address, value):
        write_bytes(console_address, bytes([value & 0xFF]))

    def write_word(console_address, value):
        write_bytes(console_address, struct.pack(">I", value & 0xFFFFFFFF))
