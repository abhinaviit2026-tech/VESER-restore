"""
InstaAPI Tray App
-----------------
System tray mein chalta hai — browser ya app band ho tab bhi
Auto-start on Windows boot, Windows notifications for every DM trigger
"""
import sys
import os
import threading
import time
import json
import webbrowser
import subprocess
import winreg
from pathlib import Path
from datetime import datetime

# ── Paths ──────────────────────────────────────────────
BASE_DIR    = Path(__file__).parent.resolve()
BACKEND_DIR = BASE_DIR / "backend"
NOTIF_FILE  = BACKEND_DIR / "data" / "notifications.jsonl"
PID_FILE    = BASE_DIR / "server.pid"
LOG_FILE    = BASE_DIR / "instaapi.log"

sys.path.insert(0, str(BACKEND_DIR))

# ── Lazy imports ───────────────────────────────────────
try:
    import pystray
    from pystray import MenuItem as Item, Menu
    from PIL import Image, ImageDraw, ImageFont
    TRAY_OK = True
except ImportError:
    TRAY_OK = False
    print("[ERROR] pystray / pillow not installed")

# ── Global state ───────────────────────────────────────
_server_thread = None
_tray_icon    = None
_running       = True
_stats         = {"sent": 0, "triggered": 0, "active_triggers": 0}
_last_notif_pos = 0   # byte position in notif file


# ══════════════════════════════════════════════════════
# ICON CREATION (Instagram gradient look)
# ══════════════════════════════════════════════════════
def make_icon(size=64, badge=None):
    """Draw a gradient camera icon with optional notification badge."""
    img  = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Background circle with gradient simulation
    for i in range(size):
        t = i / size
        r = int(245 * (1 - t) + 129 * t)
        g = int(133 * (1 - t) + 52 * t)
        b = int(41  * (1 - t) + 175 * t)
        draw.line([(0, i), (size, i)], fill=(r, g, b, 255))

    # Clip to rounded rect
    mask = Image.new("L", (size, size), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle([0, 0, size - 1, size - 1], radius=14, fill=255)
    img.putalpha(mask)

    # Camera body
    cx, cy = size // 2, size // 2
    body_r = size * 0.34
    draw.rounded_rectangle(
        [cx - body_r, cy - body_r * 0.75, cx + body_r, cy + body_r * 0.75],
        radius=size * 0.07, outline="white", width=max(2, size // 22)
    )
    # Lens
    lens_r = size * 0.19
    draw.ellipse([cx - lens_r, cy - lens_r, cx + lens_r, cy + lens_r],
                 outline="white", width=max(2, size // 22))
    # Lens shine
    sr = lens_r * 0.45
    draw.ellipse([cx - lens_r + sr * 0.4, cy - lens_r + sr * 0.4,
                  cx - lens_r + sr * 1.4, cy - lens_r + sr * 1.4],
                 fill="white")
    # Viewfinder dot
    vr = size * 0.055
    draw.ellipse([cx + body_r * 0.55 - vr, cy - body_r * 0.55 - vr,
                  cx + body_r * 0.55 + vr, cy - body_r * 0.55 + vr],
                 fill="white")

    # Notification badge
    if badge and badge > 0:
        bd = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        bdraw = ImageDraw.Draw(bd)
        br = size * 0.18
        bx, by = size - br - 2, 2
        bdraw.ellipse([bx, by, bx + br * 2, by + br * 2], fill=(248, 68, 68, 255))
        txt = str(min(badge, 9)) + ("+" if badge > 9 else "")
        try:
            font_sz = max(8, int(br * 1.1))
            font = ImageFont.truetype("arial.ttf", font_sz)
        except Exception:
            font = ImageFont.load_default()
        bdraw.text((bx + br, by + br), txt, fill="white", font=font, anchor="mm")
        img = Image.alpha_composite(img, bd)

    return img


# ══════════════════════════════════════════════════════
# WINDOWS NOTIFICATION
# ══════════════════════════════════════════════════════
def show_notification(title: str, message: str):
    """Show Windows toast notification."""
    try:
        from plyer import notification
        notification.notify(
            title=title,
            message=message,
            app_name="InstaAPI",
            timeout=6,
        )
    except Exception:
        # Fallback: PowerShell balloon
        try:
            ps = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$n = New-Object System.Windows.Forms.NotifyIcon; "
                "$n.Icon = [System.Drawing.SystemIcons]::Information; "
                "$n.BalloonTipTitle = '{title}'; "
                "$n.BalloonTipText = '{msg}'; "
                "$n.Visible = $True; "
                "$n.ShowBalloonTip(5000)"
            ).format(title=title.replace("'", ""), msg=message.replace("'", ""))
            subprocess.Popen(["powershell", "-WindowStyle", "Hidden", "-Command", ps])
        except Exception:
            pass


# ══════════════════════════════════════════════════════
# FASTAPI SERVER  (run in background thread)
# ══════════════════════════════════════════════════════
def run_server():
    """Start uvicorn in this thread."""
    try:
        import uvicorn
        uvicorn.run(
            "main:app",
            host="0.0.0.0",
            port=8000,
            log_level="warning",
            access_log=False,
        )
    except Exception as e:
        with open(LOG_FILE, "a") as f:
            f.write(f"[{datetime.now()}] Server error: {e}\n")


def start_server():
    global _server_thread
    if _server_thread and _server_thread.is_alive():
        return
    _server_thread = threading.Thread(target=run_server, daemon=True, name="uvicorn")
    _server_thread.start()
    time.sleep(2)


def is_server_alive() -> bool:
    try:
        import urllib.request
        urllib.request.urlopen("http://localhost:8000/api/stats", timeout=2)
        return True
    except Exception:
        return False


# ══════════════════════════════════════════════════════
# NOTIFICATION WATCHER
# Reads notifications.jsonl that backend writes to
# ══════════════════════════════════════════════════════
def watch_notifications():
    """Poll notification file written by backend; show Windows toasts."""
    global _last_notif_pos, _stats
    while _running:
        try:
            # Refresh stats
            import urllib.request
            r = urllib.request.urlopen("http://localhost:8000/api/stats", timeout=3)
            _stats = json.loads(r.read())
            # Update badge on icon
            if _tray_icon:
                new_icon = make_icon(badge=_stats.get("sent_24h", 0))
                _tray_icon.icon = new_icon
        except Exception:
            pass

        # Read new notifications from file
        if NOTIF_FILE.exists():
            try:
                with open(NOTIF_FILE, "r", encoding="utf-8") as f:
                    f.seek(_last_notif_pos)
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        ev = json.loads(line)
                        show_notification(
                            f"📨 DM Sent! — @{ev.get('to', 'user')}",
                            f"Keyword: {ev.get('keyword','?')}\n{ev.get('msg','')[:80]}"
                        )
                    _last_notif_pos = f.tell()
            except Exception:
                pass

        time.sleep(15)


# ══════════════════════════════════════════════════════
# AUTOSTART (Windows Registry)
# ══════════════════════════════════════════════════════
AUTOSTART_KEY  = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_NAME = "InstaAPI_DM_Bot"


def add_to_startup():
    """Add this script to Windows startup via Registry."""
    pythonw = Path(sys.executable).parent / "pythonw.exe"  # no console window
    if not pythonw.exists():
        pythonw = Path(sys.executable)
    cmd = f'"{pythonw}" "{BASE_DIR / "tray.py"}"'
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0, winreg.KEY_SET_VALUE)
        winreg.SetValueEx(key, AUTOSTART_NAME, 0, winreg.REG_SZ, cmd)
        winreg.CloseKey(key)
        return True
    except Exception as e:
        return False


def remove_from_startup():
    """Remove from Windows startup."""
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0, winreg.KEY_SET_VALUE)
        winreg.DeleteValue(key, AUTOSTART_NAME)
        winreg.CloseKey(key)
        return True
    except Exception:
        return False


def is_in_startup() -> bool:
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0, winreg.KEY_READ)
        winreg.QueryValueEx(key, AUTOSTART_NAME)
        winreg.CloseKey(key)
        return True
    except Exception:
        return False


# ══════════════════════════════════════════════════════
# TRAY MENU ACTIONS
# ══════════════════════════════════════════════════════
def open_dashboard(icon=None, item=None):
    webbrowser.open("http://localhost:8000")


def open_logs(icon=None, item=None):
    webbrowser.open("http://localhost:8000/#logs")


def toggle_startup(icon=None, item=None):
    if is_in_startup():
        ok = remove_from_startup()
        show_notification("InstaAPI", "Startup se hata diya ✅" if ok else "Error removing startup")
    else:
        ok = add_to_startup()
        show_notification("InstaAPI", "Windows startup mein add ho gaya! ✅" if ok else "Error adding startup")
    if _tray_icon:
        _tray_icon.update_menu()


def restart_server(icon=None, item=None):
    global _server_thread
    show_notification("InstaAPI", "Server restart ho raha hai…")
    _server_thread = None
    start_server()
    show_notification("InstaAPI", "Server restart complete ✅")


def status_check(icon=None, item=None):
    alive = is_server_alive()
    sent  = _stats.get("total_sent", 0)
    trigs = _stats.get("active_triggers", 0)
    show_notification(
        "InstaAPI Status",
        f"Server: {'Online ✅' if alive else 'Offline ❌'}\n"
        f"DMs Sent: {sent} | Active Triggers: {trigs}"
    )


def exit_app(icon=None, item=None):
    global _running
    _running = False
    if _tray_icon:
        _tray_icon.stop()
    os._exit(0)


# ══════════════════════════════════════════════════════
# BUILD TRAY MENU
# ══════════════════════════════════════════════════════
def build_menu():
    startup_label = "✅ Remove from Startup" if is_in_startup() else "📌 Add to Windows Startup"
    server_ok = is_server_alive()
    return Menu(
        Item("🚀 Open Dashboard",   open_dashboard, default=True),
        Item("📋 View DM Logs",     open_logs),
        Menu.SEPARATOR,
        Item(f"Server: {'🟢 Online' if server_ok else '🔴 Offline'}", None, enabled=False),
        Item(f"DMs Sent: {_stats.get('total_sent',0)}", None, enabled=False),
        Item(f"Active Triggers: {_stats.get('active_triggers',0)}", None, enabled=False),
        Menu.SEPARATOR,
        Item("🔄 Restart Server",   restart_server),
        Item("📊 Check Status",     status_check),
        Item(startup_label,         toggle_startup),
        Menu.SEPARATOR,
        Item("❌ Exit InstaAPI",    exit_app),
    )


# ══════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════
def main():
    global _tray_icon, _running

    if not TRAY_OK:
        print("pystray missing! Run: pip install pystray pillow")
        sys.exit(1)

    # Start server
    print("[InstaAPI] Starting server…")
    start_server()
    time.sleep(1.5)

    # Ensure notification file exists
    NOTIF_FILE.parent.mkdir(parents=True, exist_ok=True)
    NOTIF_FILE.touch(exist_ok=True)

    # Start notification watcher thread
    watcher = threading.Thread(target=watch_notifications, daemon=True, name="notif-watcher")
    watcher.start()

    # Show startup notification
    show_notification(
        "InstaAPI Started! 🚀",
        "Comment → DM bot chal raha hai background mein.\nDashboard: http://localhost:8000"
    )

    # Build tray icon
    icon_img = make_icon(size=64)
    _tray_icon = pystray.Icon(
        name="InstaAPI",
        icon=icon_img,
        title="InstaAPI – Comment DM Bot",
        menu=build_menu(),
    )

    # Periodically refresh menu with live stats
    def menu_refresher():
        while _running:
            time.sleep(30)
            if _tray_icon:
                try:
                    _tray_icon.menu = build_menu()
                    _tray_icon.update_menu()
                except Exception:
                    pass

    threading.Thread(target=menu_refresher, daemon=True).start()

    print("[InstaAPI] Tray icon starting — look in system tray (bottom-right) ↘")
    _tray_icon.run()


if __name__ == "__main__":
    main()
