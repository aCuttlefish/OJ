"""Capture only our own Windows console or the isolated OJ window, never the desktop."""
import ctypes as ct
from ctypes import wintypes
import os
from pathlib import Path
import secrets
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib

_hwnd = None
_title = "OJ | Huawei Cloud | " + secrets.token_hex(6)
_site = "BIT Online Judge"
_signature = b"\x89PNG\r\n\x1a\n"


def _foreground(title, pid=0):
    user = ct.windll.user32
    user.GetForegroundWindow.restype = wintypes.HWND
    handle = user.GetForegroundWindow()
    buf = ct.create_unicode_buffer(512)
    if not handle or user.IsIconic(wintypes.HWND(handle)):
        return None
    user.GetClassNameW(wintypes.HWND(handle), buf, len(buf))
    if pid:
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(wintypes.HWND(handle), ct.byref(owner))
        if owner.value != pid or buf.value != "Chrome_WidgetWin_1":
            return None
    elif buf.value not in ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"):
        return None
    user.GetWindowTextW(wintypes.HWND(handle), buf, len(buf))
    if pid:
        return handle if buf.value.startswith(title) else None
    return handle if title in buf.value else None


def start_console():
    global _hwnd
    if os.name != "nt":
        return False
    try:
        if not ct.windll.kernel32.SetConsoleTitleW(_title):
            return False
        for _ in range(12):
            time.sleep(0.06)
            _hwnd = _foreground(_title)
            if _hwnd:
                ct.windll.user32.ShowWindowAsync(wintypes.HWND(_hwnd), 3)  # maximize
                return True
    except Exception:
        pass
    return False


def _png(width, height, pixels):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    stride = (width * 3 + 3) & ~3
    rows = bytearray()
    varied = 0
    for y in range(height):
        row = bytearray(pixels[y * stride:y * stride + width * 3])
        row[0::3], row[2::3] = row[2::3], row[0::3]  # Windows BGR to RGB
        if y > 90 and any(max(c) - min(c) >= 30 for c in (row[30:-30:3], row[31:-30:3], row[32:-30:3])):
            varied += 1
        rows.append(0)
        rows.extend(row)
    if varied < 8:  # no console content, e.g. unsupported GPU rendering
        return b""
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return _signature + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows, 3)) + chunk(b"IEND", b"")


def _render(handle, title, pid):
    # Short-lived child owns all GDI objects. PrintWindow can hang on a frozen window.
    user, gdi = ct.windll.user32, ct.windll.gdi32
    user.SetProcessDPIAware()
    hwnd, rect = wintypes.HWND(handle), wintypes.RECT()
    if _foreground(title, pid) != handle or not user.GetWindowRect(hwnd, ct.byref(rect)):
        return b""
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if width < 360 or height < 180 or width * height > 24000000:
        return b""
    info = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 24, 0, 0, 0, 0, 0, 0)
    bits = ct.c_void_p()
    gdi.CreateCompatibleDC.restype = gdi.CreateDIBSection.restype = ct.c_void_p
    dc = ct.c_void_p(gdi.CreateCompatibleDC(None))
    bitmap = ct.c_void_p(gdi.CreateDIBSection(dc, info, 0, ct.byref(bits), None, 0))
    if not dc or not bitmap or not bits.value or not gdi.SelectObject(dc, bitmap):
        return b""
    if not user.PrintWindow(hwnd, dc, 2) or _foreground(title, pid) != handle:
        return b""
    gdi.GdiFlush()
    return _png(width, height, ct.string_at(bits, ((width * 3 + 3) & ~3) * height))


def _save(path, handle, title, pid=0):
    if _foreground(title, pid) != handle:
        return False
    result = subprocess.run(
        [sys.executable, "-I", str(Path(__file__).resolve()), str(handle), title, str(pid)],
        creationflags=subprocess.CREATE_NO_WINDOW, timeout=5, capture_output=True,
    )
    if result.returncode or not result.stdout.startswith(_signature) or _foreground(title, pid) != handle:
        return False
    Path(path).write_bytes(result.stdout)
    return True


def capture(path):
    if os.name != "nt":
        return False
    try:
        if not _hwnd and not start_console():
            return False
        # A previous command may have changed the title of our console.
        if not ct.windll.kernel32.SetConsoleTitleW(_title):
            return False
        sys.stdout.flush()
        time.sleep(0.25)
        return _save(path, _hwnd, _title)
    except Exception:
        return False


def capture_site(path):
    """Open a fresh, signed-out browser profile with the project's visible URL bar."""
    if os.name != "nt":
        return False
    try:
        apps = ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe")
        roots = ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")
        exe = next(p for app in apps for key in roots if os.getenv(key)
                   for p in [Path(os.environ[key]) / app] if p.is_file())
        profile = tempfile.mkdtemp(prefix="oj-site-")
        browser = handle = None
        try:
            browser = subprocess.Popen(
                [str(exe), "--user-data-dir=" + profile, "--no-first-run", "--no-default-browser-check",
                 "--disable-background-mode", "--start-maximized", "--new-window", "http://124.70.82.110/"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            for _ in range(50):
                time.sleep(0.25)
                if browser.poll() is not None:
                    return False
                handle = _foreground(_site, browser.pid)
                if handle:
                    time.sleep(2.5)  # let Vue and the problem list render
                    return _save(path, handle, _site, browser.pid)
        finally:
            if handle and browser.poll() is None and _foreground(_site, browser.pid) == handle:
                ct.windll.user32.PostMessageW(wintypes.HWND(handle), 0x0010, 0, 0)  # WM_CLOSE
                try:
                    browser.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    pass
            if browser is None or browser.poll() is not None:
                shutil.rmtree(profile, ignore_errors=True)
    except Exception:
        pass
    return False


if __name__ == "__main__" and os.name == "nt" and len(sys.argv) == 4:
    pid = int(sys.argv[3])
    if (pid == 0 and sys.argv[2].startswith("OJ | Huawei Cloud | ")) or (pid > 0 and sys.argv[2] == _site):
        sys.stdout.buffer.write(_render(int(sys.argv[1]), sys.argv[2], pid))
