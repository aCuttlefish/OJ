"""Capture only our own Windows console or the isolated OJ window, never the desktop."""
import ctypes as ct
from datetime import datetime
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
diagnostic = "未尝试截图"


def _note(message):
    global diagnostic
    diagnostic = message
    return False


_title = "OJ | Huawei Cloud | " + secrets.token_hex(6)
_site = "BIT Online Judge"
_signature = b"\x89PNG\r\n\x1a\n"


def _foreground(title, pid=0):
    user = ct.windll.user32
    user.GetForegroundWindow.restype = wintypes.HWND
    handle = user.GetForegroundWindow()
    buf = ct.create_unicode_buffer(512)
    if not handle or user.IsIconic(wintypes.HWND(handle)):
        _note("终端最小化或未取得焦点。")
        return None
    user.GetClassNameW(wintypes.HWND(handle), buf, len(buf))
    if pid:
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(wintypes.HWND(handle), ct.byref(owner))
        if owner.value != pid or buf.value != "Chrome_WidgetWin_1":
            return None
    elif buf.value not in ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"):
        _note("当前前台窗口不是本次终端，请切回终端。")
        return None
    user.GetWindowTextW(wintypes.HWND(handle), buf, len(buf))
    if pid:
        return handle if buf.value.startswith(title) else None
    if title in buf.value:
        return handle
    _note("终端标题未匹配，请关闭自定义的固定标签标题。")
    return None


def start_console():
    global _hwnd
    if os.name != "nt":
        return False
    try:
        if not ct.windll.kernel32.SetConsoleTitleW(_title):
            return _note("无法设置当前终端标题。")
        for _ in range(12):
            time.sleep(0.06)
            _hwnd = _foreground(_title)
            if _hwnd:
                ct.windll.user32.ShowWindowAsync(wintypes.HWND(_hwnd), 3)  # maximize
                return True
    except Exception as exc:
        return _note("启动终端失败 " + type(exc).__name__)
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
        if y > 42 and any(max(c) - min(c) >= 30 for c in (row[30:-30:3], row[31:-30:3], row[32:-30:3])):
            varied += 1
        rows.append(0)
        rows.extend(row)
    if varied < 8:  # no console content, e.g. unsupported GPU rendering
        return b""
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return _signature + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows, 3)) + chunk(b"IEND", b"")


def _render(handle, title, pid, method):
    # Short-lived child owns all GDI objects. PrintWindow can hang on a frozen window.
    user, gdi = ct.windll.user32, ct.windll.gdi32
    user.SetProcessDPIAware()
    hwnd, rect = wintypes.HWND(handle), wintypes.RECT()
    bounds = user.GetClientRect if method == "BitBlt" else user.GetWindowRect
    if _foreground(title, pid) != handle or not bounds(hwnd, ct.byref(rect)):
        raise SystemExit(2)
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if width < 360 or height < 180 or width * height > 24000000:
        raise SystemExit(3)
    info = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 24, 0, 0, 0, 0, 0, 0)
    bits = ct.c_void_p()
    gdi.CreateCompatibleDC.restype = gdi.CreateDIBSection.restype = ct.c_void_p
    dc = ct.c_void_p(gdi.CreateCompatibleDC(None))
    bitmap = ct.c_void_p(gdi.CreateDIBSection(dc, info, 0, ct.byref(bits), None, 0))
    gdi.SelectObject.restype = ct.c_void_p
    if not dc or not bitmap or not bits.value or not gdi.SelectObject(dc, bitmap):
        raise SystemExit(4)
    if method == "BitBlt":
        # Read the verified window client only, never the desktop or clipboard.
        user.GetDC.restype = ct.c_void_p
        src = ct.c_void_p(user.GetDC(hwnd))
        if not src:
            raise SystemExit(5)
        try:
            ok = gdi.BitBlt(dc, 0, 0, width, height, src, 0, 0, 0x00CC0020)
        finally:
            user.ReleaseDC(hwnd, src)
    else:
        ok = user.PrintWindow(hwnd, dc, 2)
    if not ok or _foreground(title, pid) != handle:
        raise SystemExit(5)
    gdi.GdiFlush()
    return _png(width, height, ct.string_at(bits, ((width * 3 + 3) & ~3) * height))


def _save(path, handle, title, pid=0):
    reasons = {2: "窗口状态变化", 3: "窗口尺寸异常", 4: "位图创建失败", 5: "窗口取图失败"}
    failures = []
    for method in ("PrintWindow", "BitBlt"):
        if _foreground(title, pid) != handle:
            return _note("目标窗口已切换，请保持本次窗口在前台。")
        try:
            result = subprocess.run(
                [sys.executable, "-I", str(Path(__file__).resolve()), str(handle), title, str(pid), method],
                creationflags=subprocess.CREATE_NO_WINDOW, timeout=6, capture_output=True,
            )
        except subprocess.TimeoutExpired:
            failures.append(method + " 超时")
            continue
        if result.returncode:
            failures.append(method + " " + reasons.get(result.returncode, "子进程错误 " + str(result.returncode)))
        elif not result.stdout.startswith(_signature):
            failures.append(method + " 画面为空")
        elif _foreground(title, pid) != handle:
            return _note("保存前窗口已切换，本次未保存。")
        else:
            Path(path).write_bytes(result.stdout)
            _note(method + " 已保存窗口截图")
            return True
    return _note("，".join(failures))


def capture(path):
    if os.name != "nt":
        return False
    try:
        if not _hwnd and not start_console():
            return False
        # A previous command may have changed the title of our console.
        if not ct.windll.kernel32.SetConsoleTitleW(_title):
            return _note("无法设置当前终端标题。")
        sys.stdout.flush()
        time.sleep(0.25)
        return _save(path, _hwnd, _title)
    except Exception as exc:
        return _note("截图失败 " + type(exc).__name__)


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


def self_test():
    # Entirely local. This entry point imports no release or SSH logic.
    if os.name != "nt":
        raise SystemExit("请在 Windows 本机运行截图自检。")
    with tempfile.TemporaryDirectory(prefix="oj-screen-") as work:
        target = Path(work) / "check.png"
        start_console()
        print("OJ   本机截图自检   " + datetime.now().astimezone().isoformat(timespec="seconds"))
        print("只测试当前窗口。无需密钥，不访问服务器，不运行部署。")
        print("画面中应能读到以下三行文字及上面的时间。")
        for i in range(1, 4):
            print(f"  {i}   OJ   Windows console capture test   0123456789")
        time.sleep(0.6)
        success = capture(target)
        print(diagnostic)
        if not success:
            print("请提供上方的错误文字。无需发送密钥。")
            return 1
        folder = Path(tempfile.mkdtemp(prefix="oj-preview-"))
        preview = folder / "OJ-截图自检.png"
        target.replace(preview)
        print("请检查预览是否清晰。图片保存在", preview)
        os.startfile(str(preview))
        return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--test"]:
        sys.exit(self_test())
    if os.name == "nt" and len(sys.argv) == 5 and sys.argv[4] in ("PrintWindow", "BitBlt"):
        pid = int(sys.argv[3])
        if (pid == 0 and sys.argv[2].startswith("OJ | Huawei Cloud | ")) or (pid > 0 and sys.argv[2] == _site):
            sys.stdout.buffer.write(_render(int(sys.argv[1]), sys.argv[2], pid, sys.argv[4]))
