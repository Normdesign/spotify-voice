"""
Hears what the PC itself is playing (Windows 10 2004 and newer), so the app can tell
  - a "Hey Jarvis" that came out of the speakers or an open-back headset from one you said
  - people talking in Discord from the game, music and everything else
Only the last few seconds are held in memory. Nothing is saved or sent.
"""
import collections
import ctypes
import os
import sys
import threading
import time

import numpy as np

RATE = 16000
EVERYTHING_BUT, ONLY = 1, 0            # PROCESS_LOOPBACK_MODE


def _open_stream(pid, mode):
    """A Windows recording of one program (and the ones it started), or of everything except it."""
    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown, COMObject
    from ctypes import POINTER, Structure, byref, c_int64, c_ubyte, c_uint16, c_uint32, c_uint64, c_void_p, c_wchar_p

    class Format(Structure):
        _pack_ = 1
        _fields_ = [("tag", c_uint16), ("channels", c_uint16), ("rate", c_uint32), ("bytes_s", c_uint32),
                    ("align", c_uint16), ("bits", c_uint16), ("extra", c_uint16)]

    class Params(Structure):
        _fields_ = [("type", c_uint32), ("pid", c_uint32), ("mode", c_uint32)]

    class PropBlob(Structure):
        _fields_ = [("vt", c_uint16), ("r1", c_uint16), ("r2", c_uint16), ("r3", c_uint16), ("size", c_uint32), ("data", c_void_p)]

    class IAgileObject(IUnknown):
        _iid_ = GUID("{94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90}")
        _methods_ = []

    class IAsyncOp(IUnknown):
        _iid_ = GUID("{72A22D78-CDE4-431D-B8CC-843A71199B6D}")
        _methods_ = [COMMETHOD([], HRESULT, "GetActivateResult", (["in"], POINTER(ctypes.c_long), "hr"),
                               (["in"], POINTER(POINTER(IUnknown)), "unk"))]

    class IHandler(IUnknown):
        _iid_ = GUID("{41D949AB-9862-444A-80F6-C261334DA5EB}")
        _methods_ = [COMMETHOD([], HRESULT, "ActivateCompleted", (["in"], POINTER(IAsyncOp), "op"))]

    class IClient(IUnknown):
        _iid_ = GUID("{1CB9AD4C-DBFA-4C32-B178-C2F568A703B2}")
        _methods_ = [
            COMMETHOD([], HRESULT, "Initialize", (["in"], c_uint32, "share"), (["in"], c_uint32, "flags"), (["in"], c_int64, "dur"),
                      (["in"], c_int64, "period"), (["in"], POINTER(Format), "fmt"), (["in"], c_void_p, "guid")),
            COMMETHOD([], HRESULT, "GetBufferSize", (["in"], POINTER(c_uint32), "n")),
            COMMETHOD([], HRESULT, "GetStreamLatency", (["in"], POINTER(c_int64), "n")),
            COMMETHOD([], HRESULT, "GetCurrentPadding", (["in"], POINTER(c_uint32), "n")),
            COMMETHOD([], HRESULT, "IsFormatSupported", (["in"], c_uint32, "share"), (["in"], c_void_p, "f"), (["in"], c_void_p, "g")),
            COMMETHOD([], HRESULT, "GetMixFormat", (["in"], c_void_p, "f")),
            COMMETHOD([], HRESULT, "GetDevicePeriod", (["in"], c_void_p, "a"), (["in"], c_void_p, "b")),
            COMMETHOD([], HRESULT, "Start"), COMMETHOD([], HRESULT, "Stop"), COMMETHOD([], HRESULT, "Reset"),
            COMMETHOD([], HRESULT, "SetEventHandle", (["in"], c_void_p, "h")),
            COMMETHOD([], HRESULT, "GetService", (["in"], POINTER(GUID), "iid"), (["in"], POINTER(c_void_p), "out"))]

    class ICapture(IUnknown):
        _iid_ = GUID("{C8ADBD64-E71E-48A0-A4DE-185C395CD317}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetBuffer", (["in"], POINTER(c_void_p), "data"), (["in"], POINTER(c_uint32), "n"),
                      (["in"], POINTER(c_uint32), "flags"), (["in"], POINTER(c_uint64), "a"), (["in"], POINTER(c_uint64), "b")),
            COMMETHOD([], HRESULT, "ReleaseBuffer", (["in"], c_uint32, "n")),
            COMMETHOD([], HRESULT, "GetNextPacketSize", (["in"], POINTER(c_uint32), "n"))]

    class Handler(COMObject):
        _com_interfaces_ = [IHandler, IAgileObject]

        def __init__(self):
            super().__init__()
            self.done = threading.Event()

        def ActivateCompleted(self, op):
            self.done.set()
            return 0

    params = Params(1, pid, mode)
    prop = PropBlob(65, 0, 0, 0, ctypes.sizeof(params), ctypes.cast(ctypes.pointer(params), c_void_p))
    handler, op = Handler(), POINTER(IAsyncOp)()
    start = ctypes.WinDLL("Mmdevapi").ActivateAudioInterfaceAsync
    start.argtypes = [c_wchar_p, POINTER(GUID), c_void_p, POINTER(IHandler), POINTER(POINTER(IAsyncOp))]
    start.restype = HRESULT
    start("VAD\\Process_Loopback", byref(IClient._iid_), ctypes.cast(ctypes.pointer(prop), c_void_p),
          handler.QueryInterface(IHandler), byref(op))
    if not handler.done.wait(5):
        raise OSError("Windows didn't answer")
    hr, unk = ctypes.c_long(), POINTER(IUnknown)()
    op.GetActivateResult(byref(hr), byref(unk))
    if hr.value < 0:
        raise OSError(f"activation failed {hr.value & 0xffffffff:#x}")
    client = unk.QueryInterface(IClient)
    fmt = Format(1, 1, RATE, RATE * 2, 2, 16, 0)
    client.Initialize(0, 0x00020000 | 0x80000000 | 0x08000000, 2_000_000, 0, byref(fmt), None)    # loopback, convert for me
    raw = c_void_p()
    client.GetService(byref(ICapture._iid_), byref(raw))
    cap = ctypes.cast(raw, POINTER(ICapture))
    client.Start()

    def read():
        """Everything that arrived since the last call."""
        got = []
        while True:
            n = c_uint32()
            cap.GetNextPacketSize(byref(n))
            if not n.value:
                return np.concatenate(got) if got else np.zeros(0, np.int16)
            data, flags = c_void_p(), c_uint32()
            cap.GetBuffer(byref(data), byref(n), byref(flags), None, None)
            if flags.value & 2 or not data.value:                     # Windows says it's silence
                got.append(np.zeros(n.value, np.int16))
            else:
                got.append(np.frombuffer((c_ubyte * (n.value * 2)).from_address(data.value), np.int16).copy())
            cap.ReleaseBuffer(n.value)
    read.close = client.Stop
    read.keep = (params, prop, handler, op, unk, client)
    return read


class Tap:
    """Keeps the last few seconds of a program's sound (or of everything except a program).
    find() returns the program's id, or None while it isn't running."""
    KEEP = 4.0

    def __init__(self, find, mode, opener=_open_stream, log=lambda m: None):
        self.find, self.mode, self.opener, self.log = find, mode, opener, log
        self.parts, self.lock = collections.deque(), threading.Lock()
        self.working = False               # False: Windows can't do this here, or not started yet
        self.pid, self.quit, self.peaks = None, threading.Event(), collections.deque()

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()
        return self

    def run(self):
        if sys.platform.startswith("win"):
            try:
                import comtypes
                comtypes.CoInitializeEx(0)
            except Exception:
                pass
        read, looked, failed = None, -99.0, 0
        while not self.quit.is_set():
            try:
                now = time.monotonic()
                if now - looked > 3:
                    looked, pid = now, self.find()
                    if pid != self.pid or (pid and read is None):
                        if read:
                            read.close()
                        read, self.pid = None, pid
                        if pid:
                            read = self.opener(pid, self.mode)
                            failed = 0
                    self.working = True                                # also true when it isn't running: it's silent
                if read:
                    self.add(read(), now)
            except Exception as e:
                failed += 1
                read, self.working = None, False
                if failed == 1:
                    self.log(f"Can't hear what the PC is playing ({e.__class__.__name__}: {e})")
                if failed >= 20:
                    return
                self.quit.wait(3)
            self.quit.wait(0.02)
        if read:
            read.close()

    def add(self, x, now):
        if not len(x):
            return
        with self.lock:
            self.parts.append((now, x))
            self.peaks.append((now, float(np.abs(x.astype(np.int32)).max()) / 32768))
            while self.parts and now - self.parts[0][0] > self.KEEP:
                self.parts.popleft()
            while self.peaks and now - self.peaks[0][0] > 0.5:
                self.peaks.popleft()

    def recent(self, seconds=KEEP):
        now = time.monotonic()
        with self.lock:
            got = [x for t, x in self.parts if now - t <= seconds]
        return np.concatenate(got) if got else np.zeros(0, np.int16)

    def level(self, seconds=0.12):
        """How loud it is right now, 0 to 1."""
        now = time.monotonic()
        with self.lock:
            return max((p for t, p in self.peaks if now - t <= seconds), default=0.0)


NOBODY = 0x7FFFFFF8                    # no program ever has this id (a real one would stay below it)


def _open_all(_pid, mode):
    """Windows only offers "everything except one program and whatever it opened". Leaving out this app would
    also leave out a game it opened for you, so leave out a program that doesn't exist."""
    try:
        return _open_stream(NOBODY, mode)
    except Exception:
        return _open_stream(os.getpid(), mode)


def everything(log):
    """All sound on this PC."""
    return Tap(os.getpid, EVERYTHING_BUT, _open_all, log)


def top_process(names):
    """The program that started the others, like the first of Discord's six processes."""
    import psutil
    found = {p.pid: p for p in psutil.process_iter(["name", "ppid"]) if (p.info["name"] or "").lower() in names}
    return min((pid for pid, p in found.items() if p.info["ppid"] not in found), default=None)
