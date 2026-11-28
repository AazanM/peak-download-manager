"""Peak Download Manager: Windows shell.

The Windows counterpart of mac/PeakApp.swift. It runs the backend in-process,
shows the UI in an Edge WebView2 window (pywebview), and keeps a tray icon.
Closing the window hides it to the tray; downloads keep going until Quit.
"""
import json
import os
import sys
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent / "backend"))
sys.path.insert(0, str(HERE))

import webview                      # noqa: E402  pywebview (WebView2 on Windows)
import pystray                      # noqa: E402
from PIL import Image               # noqa: E402

import server                       # noqa: E402

URL = f"http://{server.HOST}:{server.PORT}"
COMPACT_W, COMPACT_H = 380, 350   # compact card size (fixed)
FULL = (1080, 680)
BG = "#0B0B0B"          # card background
STATE_FILE = server.DATA_DIR / "window.json"


def get_chrome_size():
    dpi = 96
    if os.name == "nt":
        try:
            import ctypes
            if hasattr(ctypes.windll.user32, "GetDpiForSystem"):
                d = ctypes.windll.user32.GetDpiForSystem()
                if d:
                    dpi = d
        except Exception:
            pass
    scale = dpi / 96.0
    return int(round(16 * scale)), int(round(39 * scale))


CHROME_W, CHROME_H = get_chrome_size()

_instance_mutex = None
window = None
tray = None
view = {"size": "compact"}


def get_work_area(x=None, y=None):
    """Return (left, top, right, bottom) of monitor work area on Windows."""
    if os.name != "nt":
        return 0, 0, 1920, 1080
    try:
        import ctypes
        from ctypes import Structure, c_long, c_ulong, sizeof, byref

        class RECT(Structure):
            _fields_ = [("left", c_long), ("top", c_long), ("right", c_long), ("bottom", c_long)]

        class MONITORINFO(Structure):
            _fields_ = [("cbSize", c_ulong), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", c_ulong)]

        class POINT(Structure):
            _fields_ = [("x", c_long), ("y", c_long)]

        if x is not None and y is not None:
            pt = POINT(int(x), int(y))
            hmon = ctypes.windll.user32.MonitorFromPoint(pt, 2)  # MONITOR_DEFAULTTONEAREST
            if hmon:
                mi = MONITORINFO()
                mi.cbSize = sizeof(MONITORINFO)
                if ctypes.windll.user32.GetMonitorInfoW(hmon, byref(mi)):
                    return mi.rcWork.left, mi.rcWork.top, mi.rcWork.right, mi.rcWork.bottom

        rect = RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, byref(rect), 0):  # SPI_GETWORKAREA = 0x0030
            return rect.left, rect.top, rect.right, rect.bottom
    except Exception:
        pass
    return 0, 0, 1920, 1080


def clamp_geometry(w, h, x=None, y=None):
    """Clamp w, h and x, y so the window stays on a visible monitor work area."""
    left, top, right, bottom = get_work_area(x, y)
    work_w = max(100, right - left)
    work_h = max(100, bottom - top)

    min_w = COMPACT_W + CHROME_W
    min_h = COMPACT_H + CHROME_H

    w = max(min_w, min(int(w), work_w))
    h = max(min_h, min(int(h), work_h))

    if x is not None and y is not None:
        clamped_x = min(max(int(x), left), max(left, right - w))
        clamped_y = min(max(int(y), top), max(top, bottom - h))
        return w, h, clamped_x, clamped_y

    cx = left + max(0, (work_w - w) // 2)
    cy = top + max(0, (work_h - h) // 2)
    return w, h, cx, cy


def is_webview2_available():
    if os.name != "nt":
        return True
    try:
        import winreg
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            for subkey in (
                r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-9915-4726-9949-6614304F48E9}",
                r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-9915-4726-9949-6614304F48E9}",
                r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{56EB18F0-5FA0-4211-801D-2226579C2F46}",
                r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{56EB18F0-5FA0-4211-801D-2226579C2F46}",
            ):
                try:
                    with winreg.OpenKey(root, subkey) as k:
                        val, _ = winreg.QueryValueEx(k, "pv")
                        if val and val != "0.0.0.0":
                            return True
                except OSError:
                    pass
    except Exception:
        pass
    return False


def show_webview2_dialog():
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                0,
                "Microsoft Edge WebView2 Runtime is required to run Peak.\n\n"
                "Please install it from:\n"
                "https://developer.microsoft.com/microsoft-edge/webview2/",
                "Peak Download Manager",
                0x10,
            )
        except Exception:
            pass


def opened_link():
    """A magnet link or .torrent file Windows handed us (see installer.iss)."""
    arg = next((a for a in sys.argv[1:] if a.startswith("magnet:") or a.lower().endswith(".torrent")), None)
    return os.path.abspath(arg) if arg and not arg.startswith("magnet:") else arg


def post(path, body):
    req = urllib.request.Request(URL + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Origin": URL})
    urllib.request.urlopen(req, timeout=2)


def already_running():
    """Second launch: pass on any magnet/.torrent, ask the running copy to show itself, then exit."""
    try:
        with urllib.request.urlopen(URL + "/api/health", timeout=1) as r:
            if json.load(r).get("ok"):
                if link := opened_link():
                    post("/api/prompt", {"url": link})
                post("/api/app/show", {})
                return True
    except OSError:
        pass
    return False


def acquire_instance_mutex():
    """Single instance: create named mutex before starting server.
    If already exists (GetLastError() == 183), wait up to ~5s for /api/health
    and hand off as already_running() does, then exit.
    """
    global _instance_mutex
    if os.name == "nt":
        try:
            import ctypes
            _instance_mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\PeakDownloadManager")
            if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
                deadline = time.time() + 5.0
                while time.time() < deadline:
                    if already_running():
                        return False
                    time.sleep(0.25)
                already_running()
                return False
        except Exception:
            if already_running():
                return False
    elif already_running():
        return False
    return True


def load_state():
    try:
        return json.loads(STATE_FILE.read_text())
    except (OSError, ValueError):
        return {}


def save_state(**kw):
    s = {**load_state(), **kw}
    server.DATA_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(s))


def show():
    if window:
        window.show()
        window.restore()


def js(code):
    try:
        window.evaluate_js(code)
    except Exception:  # noqa: BLE001 - page not ready yet
        pass


class Api:
    """Receives the same messages the Mac app gets from WKWebView (see app.js `shell()`)."""

    def post(self, msg):
        kind = msg.get("type")
        if kind == "resize":
            self.resize(msg.get("size"), msg.get("height"))
        elif kind == "pickFolder":
            res = window.create_file_dialog(webview.FOLDER_DIALOG)
            if res:
                js(f"window.peakShell.folderPicked({json.dumps(msg.get('key'))}, {json.dumps(res[0])})")
        elif kind == "login":
            on = bool(msg.get("on"))
            server.set_start_at_login(on)
            js(f"window.peakShell.login({json.dumps(on)})")

    def resize(self, size, height=None):
        if size == view["size"]:
            return
        if size == "full":
            saved = load_state().get("full", FULL)
            w, h = saved[0], saved[1]
            pos = load_state().get("pos")
            cur_x = pos[0] if pos else getattr(window, "x", None)
            cur_y = pos[1] if pos else getattr(window, "y", None)
            w, h, cx, cy = clamp_geometry(w, h, cur_x, cur_y)
            window.resize(w, h)
            try:
                window.move(cx, cy)
            except Exception:  # noqa: BLE001
                pass
        else:
            try:
                save_state(full=[window.width, window.height], pos=[window.x, window.y])
            except Exception:
                save_state(full=[window.width, window.height])
            w, h = COMPACT_W + CHROME_W, COMPACT_H + CHROME_H
            cur_x = getattr(window, "x", None)
            cur_y = getattr(window, "y", None)
            w, h, cx, cy = clamp_geometry(w, h, cur_x, cur_y)
            window.resize(w, h)
        view["size"] = size
        save_state(view=size)                                  # reopen the way it was left


# ---------- tray ----------
def tray_icon():
    return Image.open(HERE / "ui" / "icon.png").resize((64, 64))


def quit_app(*_):
    server.shutdown()                  # stop downloads, save them as paused
    try:
        if window:
            save_state(pos=[window.x, window.y])
    except Exception:
        pass
    if tray:
        try:
            tray.stop()
        except Exception:
            pass
    if window:
        try:
            window.destroy()
        except Exception:
            pass
    os._exit(0)


def open_folder(*_):
    d = server.settings()["download_dir"]
    os.makedirs(d, exist_ok=True)
    os.startfile(d)


def tray_status():
    """Tooltip shows what the Mac Dock badge shows: active downloads + speed."""
    while True:
        try:
            s = server.stats()
            n = s["downloading"] + s["queued"]
            mb = (s.get("speed_bps") or 0) / 1e6
            tray.title = f"Peak · {n} active · {mb:.1f} MB/s" if n else "Peak Download Manager"
        except Exception:  # noqa: BLE001
            pass
        time.sleep(2)


def notify(title, body):
    try:
        tray.notify(body, title)
    except Exception:  # noqa: BLE001
        pass


def on_closing():
    """The close button hides to the tray, like the Mac app."""
    try:
        if window:
            save_state(pos=[window.x, window.y])
    except Exception:
        pass
    window.hide()
    if not load_state().get("told_tray"):
        notify("Peak is still running", "Downloads continue in the background. Right-click the tray icon to quit.")
        save_state(told_tray=True)
    return False


def main():
    global window, tray
    if not acquire_instance_mutex():
        return

    if not is_webview2_available():
        show_webview2_dialog()
        sys.exit(1)

    os.environ["PEAK_APP"] = "1"
    server.hooks["notify"] = notify
    server.hooks["show"] = lambda: show()

    try:
        httpd = server.serve()
    except OSError:
        if os.name == "nt":
            try:
                import ctypes
                ctypes.windll.user32.MessageBoxW(
                    0,
                    f"Another program is using port {server.PORT}.\n\nPlease close that program and restart Peak.",
                    "Peak Download Manager",
                    0x10,
                )
            except Exception:
                pass
        sys.exit(1)

    if link := opened_link():              # launched by a magnet click: the New download box shows it
        server.prompts.append({"url": link})
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    tray = pystray.Icon("Peak", tray_icon(), "Peak Download Manager", pystray.Menu(
        pystray.MenuItem("Show Peak", lambda *_: show(), default=True),
        pystray.MenuItem("Open downloads folder", open_folder),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit Peak", quit_app),
    ))
    tray.run_detached()
    threading.Thread(target=tray_status, daemon=True).start()

    hidden = "--hidden" in sys.argv and not opened_link()               # started at login: stay in the tray
    st = load_state()
    view["size"] = st.get("view", "compact")
    raw_w, raw_h = st.get("full", FULL) if view["size"] == "full" else (COMPACT_W + CHROME_W, COMPACT_H + CHROME_H)
    pos = st.get("pos") or ([st["x"], st["y"]] if "x" in st and "y" in st else None)
    if pos:
        w, h, x, y = clamp_geometry(raw_w, raw_h, pos[0], pos[1])
        create_kw = {"x": x, "y": y}
    else:
        w, h, _, _ = clamp_geometry(raw_w, raw_h)
        create_kw = {}

    try:
        window = webview.create_window(
            "Peak", f"{URL}/?surface=window&shell=win&view={view['size']}", width=w, height=h,
            min_size=(COMPACT_W + CHROME_W, COMPACT_H + CHROME_H), background_color=BG, js_api=Api(), hidden=hidden, text_select=False,
            **create_kw)
        window.events.closing += on_closing
        webview.start(gui="edgechromium", private_mode=False, storage_path=str(server.DATA_DIR / "webview"))
    except Exception:
        show_webview2_dialog()
        quit_app()


if __name__ == "__main__":
    main()
