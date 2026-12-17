"""InfMouse: Playful, uncluttered smart keep-awake desktop & tray app."""

from __future__ import annotations

from collections import deque
import ctypes.wintypes as wintypes
from dataclasses import dataclass
import hashlib
import json
import math
import os
import random
import re
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlparse
from urllib.request import Request, urlopen
import winreg

from PyQt6.QtCore import QAbstractNativeEventFilter, QPointF, QRectF, QSettings, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QConicalGradient,
    QDesktopServices,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QStyle,
    QStyleOptionButton,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from motion import IdleStateTracker, MoverState, generate_circle_path
from win_input import (
    MOD_ALT,
    MOD_CONTROL,
    MOD_SHIFT,
    RUN_KEY_PATH,
    TaskbarOverlay,
    WM_HOTKEY,
    WM_WTSSESSION_CHANGE,
    WTS_SESSION_LOCK,
    WTS_SESSION_UNLOCK,
    get_cursor_pos,
    get_idle_info,
    get_monitor_bounds_at,
    get_startup_command,
    is_autostart_enabled,
    move_mouse_to,
    register_hotkey,
    register_session_notification,
    register_window_message,
    send_zero_move,
    set_app_user_model_id,
    set_autostart_enabled,
    set_keep_awake,
    unregister_hotkey,
    unregister_session_notification,
)

APP_VERSION = "2.4"
APP_AUTHOR = "sarashsahu"
FEEDBACK_EMAIL = "sarashsahu.me@gmail.com"
GITHUB_REPO = "sarashsahu/infmouse-mousemover"
GITHUB_RELEASES_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
_ALLOWED_GITHUB_HOSTS = {
    "github.com",
    "www.github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
}
APP_USER_MODEL_ID = "sarashsahu.InfMouse.App"
HOTKEY_ID = 1
SINGLE_INSTANCE_KEY = "InfMouseSingleInstance"
HOTKEY_PRESETS: list[tuple[str, int, int]] = [
    ("Ctrl + Alt + M", MOD_CONTROL | MOD_ALT, ord("M")),
    ("Ctrl + Shift + M", MOD_CONTROL | MOD_SHIFT, ord("M")),
    ("Ctrl + Alt + P", MOD_CONTROL | MOD_ALT, ord("P")),
    ("Ctrl + Shift + Space", MOD_CONTROL | MOD_SHIFT, 0x20),
]

STATE_COLORS = {
    MoverState.ACTIVE: "#34d399",
    MoverState.WATCHING: "#38bdf8",
    MoverState.PAUSED: "#64748b",
}

# (label, primary_hex, secondary_hex, active_btn_css, check_hex)
THEME_PRESETS: dict[str, tuple[str, str, str, str, str]] = {
    "rainbow": (
        "Prism",
        "#38bdf8",
        "#ec4899",
        "qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0ea5e9, stop:0.5 #8b5cf6, stop:1 #ec4899)",
        "#a78bfa",
    ),
    "mint": (
        "Emerald",
        "#34d399",
        "#06b6d4",
        "qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #10b981, stop:1 #06b6d4)",
        "#34d399",
    ),
    "sky": (
        "Electric",
        "#38bdf8",
        "#6366f1",
        "qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0284c7, stop:1 #6366f1)",
        "#38bdf8",
    ),
    "rose": (
        "Neon Rose",
        "#fb7185",
        "#c084fc",
        "qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #e11d48, stop:1 #a855f7)",
        "#fb7185",
    ),
    "amber": (
        "Solar",
        "#fbbf24",
        "#f97316",
        "qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #f59e0b, stop:1 #ea580c)",
        "#fbbf24",
    ),
    "violet": (
        "Ultraviolet",
        "#a78bfa",
        "#f472b6",
        "qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #7c3aed, stop:1 #db2777)",
        "#a78bfa",
    ),
}


def build_stylesheet(theme_key: str) -> str:
    _, pri, sec, seg_bg, chk = THEME_PRESETS.get(theme_key, THEME_PRESETS["rainbow"])
    return APP_STYLESHEET_TEMPLATE.format(pri=pri, sec=sec, seg_bg=seg_bg, chk=chk)


APP_STYLESHEET_TEMPLATE = """
QWidget#rootWindow {{
    background-color: #0e1015;
    color: #f1f5f9;
    font-family: "Segoe UI Variable Text", "Segoe UI", sans-serif;
    font-size: 13px;
}}
QPushButton {{
    outline: none;
}}
QPushButton:focus {{
    border-color: #525d75;
}}
QLabel#statusPill {{
    background-color: #14171f;
    color: #8b96aa;
    border: 1px solid #232834;
    border-radius: 8px;
    font-size: 12px;
    font-weight: 500;
    padding: 0 10px;
}}
QLabel#statusPill[badgeState="active"] {{
    color: #34d399;
}}
QLabel#statusPill[badgeState="watching"] {{
    color: #38bdf8;
}}
QLabel#statusPill[badgeState="manual"] {{
    color: #fbbf24;
}}
QLabel#statusPill[badgeState="locked"] {{
    color: #fb7185;
}}
QLabel#heroTitle {{
    color: #f8fafc;
    font-size: 16px;
    font-weight: 600;
}}
QLabel#heroSub {{
    color: #8b96aa;
    font-size: 12px;
}}
QPushButton#topPill, QPushButton#quitPill {{
    background-color: #171b24;
    color: #cbd5e1;
    border: 1px solid #262c3a;
    border-radius: 8px;
    font-size: 12px;
    font-weight: 500;
    padding: 0 12px;
}}
QPushButton#topPill:hover {{
    color: #f8fafc;
    border-color: #3a4358;
    background-color: #1f2430;
}}
QPushButton#quitPill:hover {{
    color: #fda4af;
    border-color: #5c2631;
    background-color: #24161a;
}}
QPushButton#topPill:pressed, QPushButton#quitPill:pressed {{
    background-color: #13161e;
}}
QPushButton#topPill:disabled {{
    color: #64748b;
    border-color: #232834;
    background-color: #14171f;
}}
QFrame#modeSeg {{
    background-color: #14171f;
    border: 1px solid #232834;
    border-radius: 10px;
}}
QPushButton#segBtn {{
    background-color: transparent;
    color: #8b96aa;
    border: 1px solid transparent;
    border-radius: 7px;
    font-weight: 500;
    font-size: 12px;
    padding: 0 12px;
}}
QPushButton#segBtn:hover {{
    color: #e2e8f0;
}}
QPushButton#segBtn[active="true"] {{
    background-color: #232937;
    border: 1px solid #363f54;
    color: #f8fafc;
    font-weight: 600;
}}
QPushButton#segBtn:disabled {{
    color: #475569;
}}
QPushButton#footerChip {{
    background-color: #171b24;
    color: #cbd5e1;
    border: 1px solid #262c3a;
    border-radius: 8px;
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 11px;
    font-weight: 500;
    padding: 0 12px;
}}
QPushButton#footerChip:hover {{
    border-color: #3a4358;
    background-color: #1f2430;
    color: #f8fafc;
}}
QPushButton#footerChip:pressed {{
    background-color: #13161e;
}}
QPushButton#tuneBtn, QPushButton#themePill {{
    background-color: #171b24;
    color: #cbd5e1;
    border: 1px solid #262c3a;
    border-radius: 8px;
    font-size: 12px;
    font-weight: 500;
    padding: 0 12px;
}}
QPushButton#themePill {{
    padding: 0;
}}
QPushButton#tuneBtn:hover, QPushButton#themePill:hover {{
    color: #f8fafc;
    border-color: #3a4358;
    background-color: #1f2430;
}}
QPushButton#tuneBtn:pressed, QPushButton#themePill:pressed {{
    background-color: #13161e;
}}
QPushButton#swatchBtn {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 11px;
    padding: 0;
}}
QPushButton#swatchBtn:hover {{
    border-color: #475569;
}}
QPushButton#swatchBtn[selected="true"] {{
    border-color: #e2e8f0;
    background-color: #232834;
}}
QFrame#tuneCard {{
    background-color: #14171f;
    border: 1px solid #232834;
    border-radius: 12px;
}}
QLabel#tuneLabel {{
    color: #8b96aa;
    font-size: 12px;
}}
QFrame#stepperBox {{
    background-color: #1a1e28;
    border: 1px solid #282f3e;
    border-radius: 8px;
}}
QSpinBox#stepperInput {{
    background: transparent;
    border: none;
    color: #f1f5f9;
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 12px;
}}
QPushButton#stepperBtn {{
    background: transparent;
    border: none;
    border-radius: 6px;
    margin: 2px;
    color: #8b96aa;
    font-size: 14px;
    font-weight: 500;
    min-width: 24px;
    max-width: 24px;
}}
QPushButton#stepperBtn:hover {{
    background-color: #262c3b;
    color: #f8fafc;
}}
QSpinBox#stepperInput:disabled, QPushButton#stepperBtn:disabled {{
    color: #475569;
}}
QMenu {{
    background-color: #14171f;
    color: #f1f5f9;
    border: 1px solid #282f3e;
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 14px;
    border-radius: 6px;
}}
QMenu::item:selected {{
    background-color: #232834;
}}
QMenu::item:disabled {{
    color: #64748b;
}}
QMenu::separator {{
    height: 1px;
    background-color: #232834;
    margin: 4px 6px;
}}
QCheckBox#tuneCheck {{
    color: #cbd5e1;
    font-size: 12px;
    spacing: 8px;
}}
QFrame#tuneDivider {{
    background-color: #232834;
    min-height: 1px;
    max-height: 1px;
}}
QLabel#aboutLabel {{
    color: #64748b;
    font-size: 11px;
}}
QPushButton#feedbackBtn {{
    background-color: #171b24;
    color: #cbd5e1;
    border: 1px solid #262c3a;
    border-radius: 8px;
    font-size: 11px;
    font-weight: 500;
    padding: 0 10px;
}}
QPushButton#feedbackBtn:hover {{
    border-color: #3a4358;
    background-color: #1f2430;
    color: #f8fafc;
}}
QDialog#updateDialog {{
    background-color: #0e1015;
    color: #f1f5f9;
}}
QLabel#updateTitle {{
    color: #f8fafc;
    font-size: 15px;
    font-weight: 600;
}}
QLabel#updateMeta {{
    color: #8b96aa;
    font-size: 12px;
}}
QLabel#updateVerPill {{
    background-color: #11221d;
    color: #34d399;
    border: 1px solid #1f4d3d;
    border-radius: 6px;
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 11px;
    font-weight: 600;
    padding: 2px 8px;
}}
QFrame#updateNotesCard {{
    background-color: #14171f;
    border: 1px solid #232834;
    border-radius: 10px;
}}
QLabel#updateNotesText {{
    color: #cbd5e1;
    font-size: 12px;
}}
QProgressBar#updateProgress {{
    background-color: #171b24;
    border: 1px solid #262c3a;
    border-radius: 4px;
    min-height: 8px;
    max-height: 8px;
}}
QProgressBar#updateProgress::chunk {{
    background-color: #10b981;
    border-radius: 3px;
}}
QPushButton#updatePrimary {{
    background-color: #232937;
    color: #f8fafc;
    border: 1px solid #363f54;
    border-radius: 8px;
    font-size: 12px;
    font-weight: 600;
    min-height: 30px;
    padding: 0 14px;
}}
QPushButton#updatePrimary:hover {{
    background-color: #2c3446;
    border-color: #4b5773;
}}
QPushButton#updatePrimary:disabled {{
    color: #64748b;
    background-color: #171b24;
    border-color: #232834;
}}
"""


@dataclass(frozen=True)
class ReleaseInfo:
    version: str
    download_url: str
    is_direct_exe: bool
    notes: str = ""
    sha256: str = ""
    size: int = 0
    is_setup_exe: bool = False


def parse_version(raw: str) -> tuple[int, ...]:
    """Parse semantic version text (e.g. 'v2.1.0') into a normalized int tuple."""
    match = re.match(r"^\s*v?(\d+(?:\.\d+)*)", raw or "")
    if not match:
        return (0,)
    parts = [int(p) for p in match.group(1).split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def _is_trusted_github_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme == "https" and (parsed.hostname or "").lower() in _ALLOWED_GITHUB_HOSTS


def _format_release_notes(raw_body: str) -> str:
    """Extract clean bullet lines for the latest release block without raw Markdown noise."""
    lines: list[str] = []
    seen_release_heading = False
    for raw in str(raw_body or "").splitlines():
        s = raw.strip()
        if not s:
            continue
        if s == "---":
            if seen_release_heading:
                break
            continue
        if s.startswith("## "):
            if seen_release_heading:
                break
            seen_release_heading = True
            continue
        if s.startswith("# ") or s.startswith("### "):
            continue
        clean = re.sub(r"`([^`]+)`", r"\1", s)
        clean = re.sub(r"\*\*([^*]+)\*\*", r"\1", clean)
        clean = re.sub(r"\s*\([A-Za-z0-9_./-]+\.(?:py|yml|iss|txt|md|png|ico)[^)]*\)", "", clean)
        if clean.startswith("- "):
            clean = clean[2:].strip()
            if len(clean) > 120:
                clean = clean[:117].rstrip() + "..."
            lines.append(f"• {clean}")
        elif not lines:
            lines.append(clean)
        if len(lines) >= 4:
            break
    result = "\n".join(lines)
    return (result[:320].rstrip() + "...") if len(result) > 320 else result


def fetch_latest_github_release(
    api_url: str = GITHUB_RELEASES_API,
    current_version: str = APP_VERSION,
    timeout: float = 5.0,
) -> ReleaseInfo | None:
    """Return ReleaseInfo if a newer non-prerelease GitHub Release is available."""
    req = Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"InfMouse/{current_version}",
        },
    )
    with urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
        return None
    tag = str(data.get("tag_name") or "").strip()
    if not tag or parse_version(tag) <= parse_version(current_version):
        return None

    setup_asset: dict | None = None
    exe_asset: dict | None = None
    for asset in data.get("assets") or ():
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "").lower()
        url = str(asset.get("browser_download_url") or "")
        if not name.endswith(".exe") or not _is_trusted_github_url(url):
            continue
        if "setup" in name and setup_asset is None:
            setup_asset = asset
        elif exe_asset is None:
            exe_asset = asset

    chosen = setup_asset or exe_asset
    release_page = str(data.get("html_url") or "")
    download_url = (
        str(chosen.get("browser_download_url") or "")
        if chosen is not None
        else (release_page if _is_trusted_github_url(release_page) else "")
    )
    if not download_url:
        return None

    sha256 = ""
    size = 0
    if chosen is not None:
        raw_digest = str(chosen.get("digest") or "").strip().lower()
        if raw_digest.startswith("sha256:"):
            sha256 = raw_digest.split(":", 1)[1].strip()
        try:
            size = max(0, int(chosen.get("size") or 0))
        except (TypeError, ValueError):
            size = 0

    notes = _format_release_notes(str(data.get("body") or ""))
    return ReleaseInfo(
        version=tag.lstrip("vV"),
        download_url=download_url,
        is_direct_exe=chosen is not None,
        notes=notes,
        sha256=sha256,
        size=size,
        is_setup_exe=setup_asset is not None,
    )


def download_release_installer(
    release: ReleaseInfo,
    dest_dir: str | None = None,
    on_progress=None,
    is_cancelled=None,
    timeout: float = 25.0,
) -> str:
    """Download and verify a trusted GitHub release installer .exe to a temp file."""
    if not _is_trusted_github_url(release.download_url):
        raise ValueError("Untrusted download host")

    target_dir = dest_dir or tempfile.gettempdir()
    os.makedirs(target_dir, exist_ok=True)
    safe_ver = re.sub(r"[^0-9A-Za-z._-]", "_", release.version or "latest")
    final_path = os.path.join(target_dir, f"InfMouseSetup-{safe_ver}.exe")
    part_path = final_path + ".part"

    req = Request(
        release.download_url,
        headers={
            "Accept": "application/octet-stream",
            "User-Agent": f"InfMouse/{APP_VERSION}",
        },
    )
    hasher = hashlib.sha256()
    downloaded = 0
    header_magic = b""
    try:
        with urlopen(req, timeout=timeout) as resp:
            final_url = resp.geturl() if hasattr(resp, "geturl") else release.download_url
            if final_url and not _is_trusted_github_url(final_url):
                raise ValueError("Redirected to untrusted download host")
            total_hdr = resp.headers.get("Content-Length") if hasattr(resp, "headers") and resp.headers else None
            try:
                total = int(total_hdr) if total_hdr else release.size
            except ValueError:
                total = release.size

            with open(part_path, "wb") as fp:
                while True:
                    if is_cancelled is not None and is_cancelled():
                        raise RuntimeError("Download cancelled")
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    if len(header_magic) < 2:
                        header_magic += chunk[: 2 - len(header_magic)]
                    fp.write(chunk)
                    hasher.update(chunk)
                    downloaded += len(chunk)
                    if on_progress is not None:
                        on_progress(downloaded, total)

        if downloaded <= 0 or header_magic != b"MZ":
            raise RuntimeError("Downloaded file is not a valid Windows executable")
        if release.size > 0 and downloaded != release.size:
            raise RuntimeError("Downloaded file size mismatch")
        if release.sha256 and hasher.hexdigest().lower() != release.sha256.lower():
            raise RuntimeError("Checksum verification failed")
        os.replace(part_path, final_path)
        return final_path
    except Exception:
        if os.path.exists(part_path):
            try:
                os.remove(part_path)
            except OSError:
                pass
        raise


def get_installed_relaunch_exe() -> str:
    """Resolve the installed InfMouse.exe path to relaunch after silent setup."""
    subkey = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{B4A1D7E2-9F3C-4E12-8A45-7C2E9D401A01}_is1"
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ) as key:
                loc, _ = winreg.QueryValueEx(key, "InstallLocation")
                cand = os.path.join(str(loc).strip().strip('"'), "InfMouse.exe")
                if cand:
                    return cand
        except OSError:
            pass
    if getattr(sys, "frozen", False):
        return sys.executable
    return os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "InfMouse", "InfMouse.exe")


def launch_silent_update(installer_path: str, relaunch_exe: str) -> None:
    """Run downloaded setup silently in a detached helper and relaunch InfMouse."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("_MEI", "_PYI"))}
    env["INFMOUSE_SETUP_EXE"] = os.path.abspath(installer_path)
    env["INFMOUSE_RELAUNCH_EXE"] = os.path.abspath(relaunch_exe) if relaunch_exe else ""
    script = (
        "Start-Sleep -Milliseconds 500; "
        "$p = Start-Process -FilePath $env:INFMOUSE_SETUP_EXE "
        "-ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART' -Wait -PassThru; "
        "if ($p.ExitCode -eq 0 -and $env:INFMOUSE_RELAUNCH_EXE -and (Test-Path $env:INFMOUSE_RELAUNCH_EXE)) "
        "{ Start-Process -FilePath $env:INFMOUSE_RELAUNCH_EXE }; "
        "Remove-Item -LiteralPath $env:INFMOUSE_SETUP_EXE -Force -ErrorAction SilentlyContinue"
    )
    # Never combine DETACHED_PROCESS with CREATE_NO_WINDOW on Windows GUI apps (drops console/script execution).
    flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-Command", script],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
        close_fds=True,
    )


def make_swatch_icon(theme_key: str, size: int = 16) -> QIcon:
    """Render a crisp circular color swatch icon for a theme preset."""
    img = QImage(size, size, QImage.Format.Format_RGBA8888)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    c = size / 2.0
    r = size * 0.44
    if theme_key == "rainbow":
        grad = QConicalGradient(QPointF(c, c), 90.0)
        for i in range(7):
            grad.setColorAt(i / 6.0, QColor.fromHsl((i * 60) % 360, 235, 165))
        p.setBrush(QBrush(grad))
    else:
        _, pri, sec, _, _ = THEME_PRESETS[theme_key]
        grad = QLinearGradient(0, 0, size, size)
        grad.setColorAt(0.0, QColor(pri))
        grad.setColorAt(1.0, QColor(sec))
        p.setBrush(QBrush(grad))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(c, c), r, r)
    p.end()
    return QIcon(QPixmap.fromImage(img))


def apply_dark_palette(app: QApplication | None) -> None:
    """Keep Fusion base colors aligned with the dark graphite palette."""
    if app is None:
        return
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#13151b"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#f8fafc"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#232734"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#1b1e27"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#f8fafc"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#f8fafc"))
    app.setPalette(palette)


STATE_ICON_PALETTES = {
    MoverState.ACTIVE: ("#10b981", "#059669", "#6ee7b7", "#ffffff", "#ffffff"),
    MoverState.WATCHING: ("#181f2e", "#0f1420", "#38bdf8", "#f1f5f9", "#38bdf8"),
    MoverState.PAUSED: ("#1d2029", "#14161d", "#2d3344", "#64748b", "#475569"),
}

TASKBAR_BADGE_COLORS = {
    MoverState.ACTIVE: ("#10b981", "#ffffff", "InfMouse active — keeping PC awake"),
    MoverState.WATCHING: ("#38bdf8", "#0f172a", "InfMouse watching for idle"),
    MoverState.PAUSED: ("#64748b", "#0f1117", "InfMouse paused"),
}


def _lemniscate_strand(
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    t_start: float,
    t_end: float,
    steps: int = 120,
) -> QPainterPath:
    """Build a smooth parametric figure-8 strand for the infinity emblem."""
    path = QPainterPath()
    for i in range(steps + 1):
        t = t_start + (t_end - t_start) * (i / steps)
        denom = 1.0 + math.sin(t) ** 2
        x = cx + rx * math.cos(t) / denom * 1.12
        y = cy + ry * math.sin(t) * math.cos(t) / denom * 1.95
        pt = QPointF(x, y)
        if i == 0:
            path.moveTo(pt)
        else:
            path.lineTo(pt)
    return path


def _draw_woven_infinity_and_chevron(
    painter: QPainter,
    cx: float,
    cy: float,
    scale: float,
    ribbon: QColor,
    chevron: QColor,
    mask_fill: QColor | None = None,
) -> None:
    """Draw the woven infinity ribbon above a 45-degree tilted mouse cursor."""
    cy_inf = cy - scale * 0.10
    rx, ry, sw = scale * 0.248, scale * 0.136, scale * 0.056

    full = _lemniscate_strand(cx, cy_inf, rx, ry, 0.0, math.tau, steps=160)
    full.closeSubpath()
    mask_arc = _lemniscate_strand(cx, cy_inf, rx, ry, math.pi * 0.36, math.pi * 0.64, steps=32)
    over_arc = _lemniscate_strand(cx, cy_inf, rx, ry, math.pi * 0.28, math.pi * 0.72, steps=40)

    if mask_fill is None:
        size_px = max(1, round(scale))
        layer = QImage(size_px, size_px, QImage.Format.Format_RGBA8888)
        layer.fill(Qt.GlobalColor.transparent)
        lp = QPainter(layer)
        lp.setRenderHint(QPainter.RenderHint.Antialiasing)
        lp.setBrush(Qt.BrushStyle.NoBrush)
        lp.setPen(QPen(ribbon, sw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        lp.drawPath(full)
        lp.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        lp.setPen(QPen(Qt.GlobalColor.transparent, sw * 1.95, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        lp.drawPath(mask_arc)
        lp.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        lp.setPen(QPen(ribbon, sw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        lp.drawPath(over_arc)
        lp.end()
        painter.drawImage(0, 0, layer)
    else:
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(ribbon, sw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPath(full)
        painter.setPen(QPen(mask_fill, sw * 1.95, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        painter.drawPath(mask_arc)
        painter.setPen(QPen(ribbon, sw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(over_arc)

    painter.save()
    painter.translate(cx + scale * 0.012, cy + scale * 0.168)
    painter.rotate(-45.0)
    cursor = QPainterPath()
    cursor.moveTo(0.0, -scale * 0.116)
    cursor.lineTo(-scale * 0.092, scale * 0.048)
    cursor.lineTo(-scale * 0.026, scale * 0.028)
    cursor.lineTo(-scale * 0.026, scale * 0.106)
    cursor.lineTo(scale * 0.026, scale * 0.106)
    cursor.lineTo(scale * 0.026, scale * 0.028)
    cursor.lineTo(scale * 0.092, scale * 0.048)
    cursor.closeSubpath()
    painter.setPen(QPen(chevron, max(1.0, scale * 0.018), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(chevron)
    painter.drawPath(cursor)
    painter.restore()


def make_tray_icon(state: MoverState) -> QIcon:
    """Render the circular InfMouse logo with a state-coded background for taskbar and tray."""
    top_hex, bot_hex, border_hex, ribbon_hex, chev_hex = STATE_ICON_PALETTES[state]
    icon = QIcon()
    for size in (16, 20, 24, 32, 48, 64):
        img = QImage(size, size, QImage.Format.Format_RGBA8888)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        cx = cy = size / 2.0
        radius = size * 0.455
        grad = QLinearGradient(cx, cy - radius, cx, cy + radius)
        grad.setColorAt(0.0, QColor(top_hex))
        grad.setColorAt(1.0, QColor(bot_hex))
        p.setPen(QPen(QColor(border_hex), max(1.4, size * 0.03)))
        p.setBrush(grad)
        p.drawEllipse(QPointF(cx, cy), radius, radius)

        _draw_woven_infinity_and_chevron(
            p, cx, cy, float(size), QColor(ribbon_hex), QColor(chev_hex), mask_fill=None
        )
        p.end()
        icon.addPixmap(QPixmap.fromImage(img))
    return icon


def make_taskbar_overlay_image(state: MoverState, size: int = 16) -> QImage:
    """Render a crisp 16x16 state badge for the Windows taskbar button overlay."""
    fill_hex, center_hex, _ = TASKBAR_BADGE_COLORS[state]
    img = QImage(size, size, QImage.Format.Format_RGBA8888)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    c = size / 2.0
    r = size * 0.44
    p.setPen(QPen(QColor("#0f1117"), max(1.5, size * 0.12)))
    p.setBrush(QColor(fill_hex))
    p.drawEllipse(QPointF(c, c), r, r)
    if state == MoverState.ACTIVE:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(center_hex))
        p.drawEllipse(QPointF(c, c), r * 0.34, r * 0.34)
    p.end()
    return img


class GlobalHotkeyFilter(QAbstractNativeEventFilter):
    """Forwards Win32 WM_HOTKEY, session lock, and taskbar recreation events."""

    def __init__(
        self,
        on_hotkey,
        on_session_change=None,
        on_taskbar_created=None,
        hwnd: int | None = None,
    ) -> None:
        super().__init__()
        self._on_hotkey = on_hotkey
        self._on_session_change = on_session_change
        self._on_taskbar_created = on_taskbar_created
        self._hwnd = hwnd
        self._taskbar_btn_msg = register_window_message("TaskbarButtonCreated")
        self._taskbar_tray_msg = register_window_message("TaskbarCreated")

    def nativeEventFilter(self, eventType, message):  # noqa: N802 (Qt override)
        if eventType == b"windows_generic_MSG" and message is not None:
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                self._on_hotkey()
                return True, 0
            if (
                msg.message == WM_WTSSESSION_CHANGE
                and self._on_session_change is not None
                and (self._hwnd is None or (msg.hWnd or 0) == self._hwnd)
            ):
                if msg.wParam == WTS_SESSION_LOCK:
                    self._on_session_change(True)
                elif msg.wParam == WTS_SESSION_UNLOCK:
                    self._on_session_change(False)
            elif (
                self._on_taskbar_created is not None
                and msg.message in (self._taskbar_btn_msg, self._taskbar_tray_msg)
                and msg.message != 0
                and (self._hwnd is None or (msg.hWnd or 0) in (0, self._hwnd))
            ):
                self._on_taskbar_created()
        return False, 0


class CleanCheckBox(QCheckBox):
    """Checkbox rendering a crisp rounded box and stroke checkmark without platform artifacts."""

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt override)
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        style = self.style()
        box = style.subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, opt, self)
        label_rect = style.subElementRect(QStyle.SubElement.SE_CheckBoxContents, opt, self)

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        rx = QRectF(box).adjusted(0.5, 0.5, -0.5, -0.5)
        if self.isChecked():
            p.setPen(QPen(QColor("#e2e8f0"), 1.0))
            p.setBrush(QColor("#e2e8f0"))
            p.drawRoundedRect(rx, 4.5, 4.5)
            p.setPen(QPen(QColor("#0e1015"), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            cx, cy, s = rx.center().x(), rx.center().y(), rx.width()
            check = QPainterPath()
            check.moveTo(cx - s * 0.24, cy + s * 0.02)
            check.lineTo(cx - s * 0.05, cy + s * 0.21)
            check.lineTo(cx + s * 0.27, cy - s * 0.17)
            p.drawPath(check)
        else:
            p.setPen(QPen(QColor("#3a4358" if self.underMouse() else "#2a3140"), 1.0))
            p.setBrush(QColor("#1a1e28"))
            p.drawRoundedRect(rx, 4.5, 4.5)

        p.setPen(QColor("#cbd5e1"))
        p.drawText(label_rect, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self.text())


class StepperSpin(QFrame):
    """Compact pill stepper wrapping a buttonless QSpinBox."""

    def __init__(self, minimum: int, maximum: int, value: int, suffix: str) -> None:
        super().__init__()
        self.setObjectName("stepperBox")
        self.setFixedHeight(32)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setSpacing(0)

        self._minus = QPushButton("−")
        self._minus.setObjectName("stepperBtn")
        self._minus.setCursor(Qt.CursorShape.PointingHandCursor)
        self._minus.setAutoRepeat(True)
        self._minus.setAutoDefault(False)
        self._minus.setDefault(False)
        self._minus.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._spin = QSpinBox()
        self._spin.setObjectName("stepperInput")
        self._spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self._spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._spin.setRange(minimum, maximum)
        self._spin.setValue(value)
        self._spin.setSuffix(suffix)
        self._spin.setKeyboardTracking(False)
        self.valueChanged = self._spin.valueChanged

        self._plus = QPushButton("+")
        self._plus.setObjectName("stepperBtn")
        self._plus.setCursor(Qt.CursorShape.PointingHandCursor)
        self._plus.setAutoRepeat(True)
        self._plus.setAutoDefault(False)
        self._plus.setDefault(False)
        self._plus.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._minus.clicked.connect(self._spin.stepDown)
        self._plus.clicked.connect(self._spin.stepUp)

        layout.addWidget(self._minus)
        layout.addWidget(self._spin, 1)
        layout.addWidget(self._plus)

    def value(self) -> int:
        return self._spin.value()

    def setValue(self, val: int) -> None:  # noqa: N802 (Qt naming parity)
        self._spin.setValue(val)


class MouseHeroButton(QPushButton):
    """Tactile instrument dial: shows state, radial ticks, ping ripple, and toggles pause."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(160, 160)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFlat(True)

        self._state = MoverState.WATCHING
        self._idle_ratio = 0.0
        self._still_mode = True
        self._theme = "rainbow"
        self._locked = False
        self._accent_hex = STATE_COLORS[MoverState.WATCHING]
        self._phase = 0.0
        self._bounce = 0.0
        self._hovered = False
        self._trail: deque[tuple[float, float]] = deque(maxlen=20)

        self._bounce_timer = QTimer(self)
        self._bounce_timer.setInterval(25)
        self._bounce_timer.timeout.connect(self._tick_bounce)

        self._fx_timer = QTimer(self)
        self._fx_timer.setInterval(40)
        self._fx_timer.timeout.connect(self._tick_fx)

    def _sync_fx_timer(self) -> None:
        want = self._theme == "rainbow" and self._state != MoverState.PAUSED and not self._locked and self.isVisible()
        if want and not self._fx_timer.isActive():
            self._fx_timer.start()
        elif not want and self._fx_timer.isActive():
            self._fx_timer.stop()

    def showEvent(self, event) -> None:  # noqa: N802 (Qt override)
        super().showEvent(event)
        self._sync_fx_timer()

    def hideEvent(self, event) -> None:  # noqa: N802 (Qt override)
        super().hideEvent(event)
        self._sync_fx_timer()

    def _tick_fx(self) -> None:
        self._phase = (self._phase + 3.0) % 360.0
        self.update()

    def set_status(
        self,
        state: MoverState,
        idle_ratio: float,
        still_mode: bool,
        accent_hex: str | None = None,
        theme: str | None = None,
        locked: bool = False,
    ) -> None:
        clamped_ratio = max(0.0, min(1.0, idle_ratio))
        resolved_accent = accent_hex or STATE_COLORS[state]
        resolved_theme = theme or self._theme
        had_trail = bool(self._trail) and (state != MoverState.ACTIVE or still_mode)
        if had_trail:
            self._trail.clear()
        if (
            self._state == state
            and abs(self._idle_ratio - clamped_ratio) < 1e-4
            and self._still_mode == still_mode
            and self._accent_hex == resolved_accent
            and self._theme == resolved_theme
            and self._locked == locked
            and not had_trail
        ):
            self._sync_fx_timer()
            return
        self._state = state
        self._idle_ratio = clamped_ratio
        self._still_mode = still_mode
        self._accent_hex = resolved_accent
        self._theme = resolved_theme
        self._locked = locked
        self._sync_fx_timer()
        self.update()

    def trigger_ping_bounce(self) -> None:
        self._bounce = 1.0
        if not self._bounce_timer.isActive():
            self._bounce_timer.start()
        self.update()

    def push_offset(self, dx: float, dy: float, max_drift: float = 45.0) -> None:
        nx = max(-1.0, min(1.0, dx / max(1.0, max_drift)))
        ny = max(-1.0, min(1.0, dy / max(1.0, max_drift)))
        self._trail.append((nx, ny))
        self.update()

    def _tick_bounce(self) -> None:
        self._bounce = max(0.0, self._bounce - 0.09)
        if self._bounce <= 0.0:
            self._bounce_timer.stop()
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802 (Qt override)
        self._hovered = True
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802 (Qt override)
        self._hovered = False
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt override)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        cx, cy = self.width() / 2.0, self.height() / 2.0
        is_rainbow = self._theme == "rainbow" and self._state != MoverState.PAUSED and not self._locked
        _, theme_pri, theme_sec, _, _ = THEME_PRESETS.get(self._theme, THEME_PRESETS["rainbow"])
        use_theme_grad = not is_rainbow and self._state != MoverState.PAUSED and not self._locked
        accent = (
            QColor.fromHsl(round(self._phase) % 360, 235, 165)
            if is_rainbow
            else QColor(theme_pri if use_theme_grad else self._accent_hex)
        )
        ring_r = 60.0 + self._bounce * 2.5

        if is_rainbow:
            ring_grad = QConicalGradient(QPointF(cx, cy), 90.0 - self._phase)
            for idx in range(7):
                ring_grad.setColorAt(idx / 6.0, QColor.fromHsl((round(self._phase) + idx * 60) % 360, 235, 165))
            ring_brush = QBrush(ring_grad)
        elif use_theme_grad:
            ring_grad = QLinearGradient(cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r)
            ring_grad.setColorAt(0.0, QColor(theme_pri))
            ring_grad.setColorAt(1.0, QColor(theme_sec))
            ring_brush = QBrush(ring_grad)
        else:
            ring_brush = QBrush(accent)

        # 24 radial instrument tick marks around the dial bezel.
        tick_count = 24
        lit_ticks = (
            tick_count
            if self._state == MoverState.ACTIVE
            else round(self._idle_ratio * tick_count)
            if self._state == MoverState.WATCHING
            else 0
        )
        for i in range(tick_count):
            ang = -math.pi / 2.0 + (i / tick_count) * math.tau
            is_major = i % 6 == 0
            r_in = 68.0
            r_out = 75.0 if is_major else 72.5
            is_lit = i < lit_ticks and self._state != MoverState.PAUSED
            if is_lit and is_rainbow:
                tick_col = QColor.fromHsl((round(self._phase) + round(i * 360 / tick_count)) % 360, 235, 170)
            elif is_lit and use_theme_grad:
                c1, c2 = QColor(theme_pri), QColor(theme_sec)
                f = i / max(1, tick_count - 1)
                tick_col = QColor(
                    round(c1.red() + (c2.red() - c1.red()) * f),
                    round(c1.green() + (c2.green() - c1.green()) * f),
                    round(c1.blue() + (c2.blue() - c1.blue()) * f),
                )
            elif is_lit:
                tick_col = QColor(accent)
            elif is_major:
                tick_col = QColor("#363e52")
            else:
                tick_col = QColor("#242937")
            painter.setPen(QPen(tick_col, 1.8 if is_major else 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(
                QPointF(cx + math.cos(ang) * r_in, cy + math.sin(ang) * r_in),
                QPointF(cx + math.cos(ang) * r_out, cy + math.sin(ang) * r_out),
            )

        # Subtle prism halo when ACTIVE in vibrant themes.
        if self._state == MoverState.ACTIVE and (is_rainbow or use_theme_grad):
            halo_pen = QPen(ring_brush, 9.0 + self._bounce * 3.0)
            painter.save()
            painter.setOpacity(0.11 + self._bounce * 0.14)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(halo_pen)
            painter.drawEllipse(QPointF(cx, cy), ring_r, ring_r)
            painter.restore()

        # Expanding ping ripple ring when a keep-awake ping/glide completes.
        if self._bounce > 0.0:
            ripple_pen = QPen(ring_brush, 2.2)
            painter.save()
            painter.setOpacity(0.75 * self._bounce)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(ripple_pen)
            rr = ring_r + (1.0 - self._bounce) * 14.0
            painter.drawEllipse(QPointF(cx, cy), rr, rr)
            painter.restore()

        # Progress / status track ring.
        ring_rect = QRectF(cx - ring_r, cy - ring_r, ring_r * 2, ring_r * 2)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#1e2330"), 4.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawEllipse(ring_rect)

        if self._state == MoverState.WATCHING and self._idle_ratio > 0.0:
            painter.setPen(QPen(ring_brush, 4.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(ring_rect, 90 * 16, round(-self._idle_ratio * 360 * 16))
            tip_ang = -math.pi / 2.0 + self._idle_ratio * math.tau
            tip_pt = QPointF(cx + math.cos(tip_ang) * ring_r, cy + math.sin(tip_ang) * ring_r)
            tip_col = (
                QColor.fromHsl((round(self._phase) + round(self._idle_ratio * 360)) % 360, 235, 175)
                if is_rainbow
                else QColor(accent)
            )
            painter.setPen(QPen(tip_col, 1.8))
            painter.setBrush(QColor("#f8fafc"))
            painter.drawEllipse(tip_pt, 3.3, 3.3)
        elif self._state == MoverState.ACTIVE:
            painter.setPen(QPen(ring_brush, 4.6))
            painter.drawEllipse(ring_rect)

        # Recessed tactile hardware disc.
        disc_r = 49.0 - (1.5 if self.isDown() else 0.0)
        grad = QLinearGradient(cx, cy - disc_r, cx, cy + disc_r)
        if self._hovered:
            grad.setColorAt(0.0, QColor("#272d3d"))
            grad.setColorAt(1.0, QColor("#1b202c"))
        else:
            grad.setColorAt(0.0, QColor("#1f2432"))
            grad.setColorAt(1.0, QColor("#151822"))
        rim_pen = QPen(ring_brush, 1.5) if self._hovered else QPen(QColor("#2f3648"), 1.3)
        painter.setPen(rim_pen)
        painter.setBrush(grad)
        painter.drawEllipse(QPointF(cx, cy), disc_r, disc_r)

        # Optional subtle circular motion trail inside the disc when Gentle Move is active.
        if self._state == MoverState.ACTIVE and not self._still_mode and len(self._trail) >= 2:
            pts = [QPointF(cx + nx * 28, cy + ny * 28) for nx, ny in self._trail]
            for i in range(len(pts) - 1):
                c = (
                    QColor.fromHsl((round(self._phase) + i * 18) % 360, 235, 170)
                    if is_rainbow
                    else QColor(accent)
                )
                c.setAlpha(round(55 + 165 * ((i + 1) / len(pts))))
                painter.setPen(QPen(c, 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(pts[i], pts[i + 1])

        chevron_col = QColor.fromHsl((round(self._phase) + 140) % 360, 235, 170) if is_rainbow else accent
        self._draw_infinity_emblem(painter, cx, cy - self._bounce * 2.5, chevron_col, QColor("#1a1e2a"))
        painter.end()

    def _draw_infinity_emblem(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        accent: QColor,
        disc_fill: QColor,
    ) -> None:
        ribbon = QColor("#f1f5f9") if self._state != MoverState.PAUSED else QColor("#64748b")
        chevron_color = accent
        _draw_woven_infinity_and_chevron(painter, cx, cy, 98.0, ribbon, chevron_color, mask_fill=disc_fill)


class UpdateDialog(QDialog):
    """Dark in-app self-update dialog with version badge, notes card, and live progress."""

    def __init__(self, release: ReleaseInfo, icon: QIcon, stylesheet: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("updateDialog")
        self.setWindowTitle("InfMouse Update")
        self.setWindowIcon(icon)
        self.setStyleSheet(stylesheet)
        self.setFixedWidth(380)
        self._dl_start_t = 0.0

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(12)
        emblem = QLabel()
        emblem.setPixmap(icon.pixmap(44, 44))
        emblem.setFixedSize(44, 44)
        head.addWidget(emblem, alignment=Qt.AlignmentFlag.AlignTop)

        text_col = QVBoxLayout()
        text_col.setSpacing(6)
        self._title_lbl = QLabel("InfMouse Update Available")
        self._title_lbl.setObjectName("updateTitle")
        text_col.addWidget(self._title_lbl)

        badge_row = QHBoxLayout()
        badge_row.setSpacing(8)
        ver_pill = QLabel(f"v{APP_VERSION}  →  v{release.version}")
        ver_pill.setObjectName("updateVerPill")
        badge_row.addWidget(ver_pill)
        if release.size > 0:
            size_lbl = QLabel(f"{release.size / 1_048_576:.1f} MB")
            size_lbl.setObjectName("updateMeta")
            badge_row.addWidget(size_lbl)
        badge_row.addStretch(1)
        text_col.addLayout(badge_row)
        head.addLayout(text_col, 1)
        root.addLayout(head)

        if release.notes:
            notes_card = QFrame()
            notes_card.setObjectName("updateNotesCard")
            notes_layout = QVBoxLayout(notes_card)
            notes_layout.setContentsMargins(12, 10, 12, 10)
            notes_layout.setSpacing(4)
            notes_lbl = QLabel(release.notes)
            notes_lbl.setObjectName("updateNotesText")
            notes_lbl.setWordWrap(True)
            notes_layout.addWidget(notes_lbl)
            root.addWidget(notes_card)

        self._status_lbl = QLabel(
            "Downloads, verifies SHA-256, and restarts automatically."
            if release.is_setup_exe
            else "Open GitHub Releases to download the latest version."
        )
        self._status_lbl.setObjectName("updateMeta")
        self._status_lbl.setWordWrap(True)
        root.addWidget(self._status_lbl)

        self._progress = QProgressBar()
        self._progress.setObjectName("updateProgress")
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._progress.setTextVisible(False)
        self._progress.hide()
        root.addWidget(self._progress)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self._skip_btn = QPushButton("Skip version")
        self._skip_btn.setObjectName("topPill")
        self._skip_btn.setFixedHeight(32)

        self._later_btn = QPushButton("Later")
        self._later_btn.setObjectName("topPill")
        self._later_btn.setFixedHeight(32)

        self._update_btn = QPushButton("Update Now" if release.is_setup_exe else "Download from GitHub")
        self._update_btn.setObjectName("updatePrimary")
        self._update_btn.setFixedHeight(32)

        for btn in (self._skip_btn, self._later_btn, self._update_btn):
            btn.setAutoDefault(False)
            btn.setDefault(False)
            btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)

        btn_row.addWidget(self._skip_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self._later_btn)
        btn_row.addWidget(self._update_btn)
        root.addLayout(btn_row)

    def buttons(self) -> list[QPushButton]:
        return [self._update_btn, self._skip_btn, self._later_btn]

    def set_progress(self, done: int, total: int) -> None:
        if self._dl_start_t <= 0.0:
            self._dl_start_t = time.monotonic()
        elapsed = max(0.25, time.monotonic() - self._dl_start_t)
        speed_mbs = (done / 1_048_576) / elapsed
        speed_text = f" · {speed_mbs:.1f} MB/s" if done > 262_144 else ""
        self._progress.show()
        if total > 0:
            pct = min(100, round(done * 100 / total))
            self._progress.setRange(0, 100)
            self._progress.setValue(pct)
            self._status_lbl.setText(
                f"Downloading update... {pct}% ({done / 1_048_576:.1f} / {total / 1_048_576:.1f} MB{speed_text})"
            )
        else:
            self._progress.setRange(0, 0)
            self._status_lbl.setText(f"Downloading update... {done / 1_048_576:.1f} MB{speed_text}")
        self.adjustSize()


class InfMouseWindow(QWidget):
    """Playful, low-clutter keep-awake window backed by a system tray icon."""

    _update_check_ready = pyqtSignal(object, bool, bool)
    _update_download_progress = pyqtSignal(int, int)
    _update_download_done = pyqtSignal(str, str)

    def __init__(
        self,
        settings: QSettings | None = None,
        startup_subkey: str = RUN_KEY_PATH,
        check_updates: bool = True,
    ) -> None:
        super().__init__()
        self.setObjectName("rootWindow")
        self.setWindowTitle("InfMouse")
        self.setFixedWidth(320)

        self._settings = settings if settings is not None else QSettings("InfMouse", "InfMouse")
        self._startup_subkey = startup_subkey
        self._check_updates_enabled = check_updates
        self._rng = random.Random()
        self._tracker = IdleStateTracker()
        self._quitting = False
        self._tray_notified = False
        self._checking_updates = False
        self._downloading_update = False
        self._download_cancelled = False
        self._active_release: ReleaseInfo | None = None
        self._update_dialog: UpdateDialog | None = None
        self._pending_path: list[tuple[int, int]] = []
        self._expected_step_pos: tuple[int, int] | None = None
        self._last_icon_state: MoverState | None = None
        self._taskbar_overlay = TaskbarOverlay()
        self._awake_flag = False
        self._input_blocked = False
        self._session_locked = False
        self._resume_on_unlock: MoverState | None = None
        self._still_mode = True
        self._theme_key = "rainbow"
        self._hotkey_idx = 0
        self._hotkey_registered = False

        self._build_ui()
        self._load_settings()
        self._apply_theme_ui()
        self._idle_spin.valueChanged.connect(self._save_settings)
        self._interval_spin.valueChanged.connect(self._save_settings)
        self._radius_spin.valueChanged.connect(self._save_settings)
        self._build_tray()
        self._init_autostart()
        self._setup_timers()

        self._hwnd = int(self.winId())
        self._register_initial_hotkey()
        register_session_notification(self._hwnd)
        self._update_check_ready.connect(self._on_update_check_ready)
        self._update_download_progress.connect(self._on_download_progress)
        self._update_download_done.connect(self._on_download_done)
        self._refresh_ui(idle_ms=0)

    def _build_ui(self) -> None:
        apply_dark_palette(QApplication.instance())
        self.setStyleSheet(build_stylesheet(self._theme_key))

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        # Quiet header: compact status readout + aligned utility buttons
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)
        self._status_pill = QLabel("● Watching")
        self._status_pill.setObjectName("statusPill")
        self._status_pill.setFixedHeight(28)
        self._status_pill.setMinimumWidth(92)
        top_bar.addWidget(self._status_pill)
        top_bar.addStretch(1)

        hide_btn = QPushButton("Tray")
        hide_btn.setObjectName("topPill")
        hide_btn.setFixedSize(56, 28)
        hide_btn.setAutoDefault(False)
        hide_btn.setDefault(False)
        hide_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        hide_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        hide_btn.setToolTip("Minimize to system tray")
        hide_btn.clicked.connect(self.hide)
        top_bar.addWidget(hide_btn)

        quit_btn = QPushButton("Quit")
        quit_btn.setObjectName("quitPill")
        quit_btn.setFixedSize(56, 28)
        quit_btn.setAutoDefault(False)
        quit_btn.setDefault(False)
        quit_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        quit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        quit_btn.clicked.connect(self.quit_app)
        top_bar.addWidget(quit_btn)
        root.addLayout(top_bar)

        # Playful interactive hero centerpiece
        hero_box = QVBoxLayout()
        hero_box.setSpacing(4)
        hero_box.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._hero_btn = MouseHeroButton()
        self._hero_btn.clicked.connect(self.toggle_pause)
        hero_box.addWidget(self._hero_btn, alignment=Qt.AlignmentFlag.AlignCenter)
        hero_box.addSpacing(4)

        self._hero_title = QLabel("Watching")
        self._hero_title.setObjectName("heroTitle")
        self._hero_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_box.addWidget(self._hero_title)

        self._hero_sub = QLabel("Tap orb to pause")
        self._hero_sub.setObjectName("heroSub")
        self._hero_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_box.addWidget(self._hero_sub)
        root.addLayout(hero_box)

        # Clean 2-pill mode toggles grouped closely together
        seg_group = QVBoxLayout()
        seg_group.setSpacing(8)
        self._still_btn, self._move_btn, mode_frame = self._make_seg_pair(
            "Keep Still",
            "Gentle Move",
            lambda: self._set_mode(True),
            lambda: self._set_mode(False),
        )
        seg_group.addWidget(mode_frame)

        self._auto_btn, self._manual_btn, trigger_frame = self._make_seg_pair(
            "Auto",
            "Manual",
            lambda: self._set_trigger_mode(False),
            lambda: self._set_trigger_mode(True),
        )
        seg_group.addWidget(trigger_frame)
        root.addLayout(seg_group)

        # Collapsible tuning drawer aligned on a 2-column 4px grid
        self._tune_card = QFrame()
        self._tune_card.setObjectName("tuneCard")
        tune_root = QVBoxLayout(self._tune_card)
        tune_root.setContentsMargins(12, 12, 12, 12)
        tune_root.setSpacing(12)

        tune_grid = QGridLayout()
        tune_grid.setHorizontalSpacing(12)
        tune_grid.setVerticalSpacing(4)
        tune_grid.setColumnStretch(0, 1)
        tune_grid.setColumnStretch(1, 1)

        lbl_wait = QLabel("Idle wait")
        lbl_wait.setObjectName("tuneLabel")
        self._idle_spin = StepperSpin(3, 600, 15, " s")
        tune_grid.addWidget(lbl_wait, 0, 0)
        tune_grid.addWidget(self._idle_spin, 1, 0)

        lbl_int = QLabel("Interval")
        lbl_int.setObjectName("tuneLabel")
        self._interval_spin = StepperSpin(2, 300, 8, " s")
        tune_grid.addWidget(lbl_int, 0, 1)
        tune_grid.addWidget(self._interval_spin, 1, 1)

        lbl_radius = QLabel("Circle radius")
        lbl_radius.setObjectName("tuneLabel")
        self._radius_spin = StepperSpin(8, 150, 28, " px")
        tune_grid.setRowMinimumHeight(2, 6)
        tune_grid.addWidget(lbl_radius, 3, 0, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        tune_grid.addWidget(self._radius_spin, 3, 1)
        tune_root.addLayout(tune_grid)

        self._startup_chk = CleanCheckBox("Start with Windows")
        self._startup_chk.setObjectName("tuneCheck")
        self._startup_chk.setFixedHeight(20)
        self._startup_chk.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._startup_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        self._startup_chk.clicked.connect(self._set_autostart)
        tune_root.addWidget(self._startup_chk)

        theme_row = QHBoxLayout()
        theme_row.setSpacing(6)
        lbl_theme = QLabel("Dial color")
        lbl_theme.setObjectName("tuneLabel")
        theme_row.addWidget(lbl_theme)
        theme_row.addStretch(1)
        self._swatch_btns: dict[str, QPushButton] = {}
        for key, (label, _, _, _, _) in THEME_PRESETS.items():
            swatch = QPushButton()
            swatch.setObjectName("swatchBtn")
            swatch.setFixedSize(22, 22)
            swatch.setAutoDefault(False)
            swatch.setDefault(False)
            swatch.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            swatch.setIcon(make_swatch_icon(key, 14))
            swatch.setCursor(Qt.CursorShape.PointingHandCursor)
            swatch.setToolTip(label)
            swatch.clicked.connect(lambda _checked=False, k=key: self._set_theme(k))
            theme_row.addWidget(swatch)
            self._swatch_btns[key] = swatch
        tune_root.addLayout(theme_row)

        divider = QFrame()
        divider.setObjectName("tuneDivider")
        tune_root.addWidget(divider)

        about_row = QHBoxLayout()
        about_row.setSpacing(8)
        self._about_label = QLabel(f"v{APP_VERSION} · © 2026 {APP_AUTHOR}")
        self._about_label.setObjectName("aboutLabel")
        about_row.addWidget(self._about_label)
        about_row.addStretch(1)

        self._feedback_btn = QPushButton("Feedback ↗")
        self._feedback_btn.setObjectName("feedbackBtn")
        self._feedback_btn.setFixedHeight(28)
        self._feedback_btn.setAutoDefault(False)
        self._feedback_btn.setDefault(False)
        self._feedback_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._feedback_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._feedback_btn.setToolTip(f"mailto:{FEEDBACK_EMAIL}")
        self._feedback_btn.clicked.connect(self._open_feedback)
        about_row.addWidget(self._feedback_btn)
        tune_root.addLayout(about_row)

        self._tune_card.hide()
        root.addWidget(self._tune_card)

        # Quiet footer: aligned 32px utility controls
        footer = QHBoxLayout()
        footer.setSpacing(8)
        self._hotkey_btn = QPushButton("Ctrl + Alt + M")
        self._hotkey_btn.setObjectName("footerChip")
        self._hotkey_btn.setFixedHeight(32)
        self._hotkey_btn.setAutoDefault(False)
        self._hotkey_btn.setDefault(False)
        self._hotkey_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._hotkey_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hotkey_btn.setToolTip("Global pause/resume hotkey (click to switch)")
        self._hotkey_btn.clicked.connect(self._cycle_hotkey)
        footer.addWidget(self._hotkey_btn)

        footer.addStretch(1)

        self._theme_btn = QPushButton()
        self._theme_btn.setObjectName("themePill")
        self._theme_btn.setFixedSize(32, 32)
        self._theme_btn.setAutoDefault(False)
        self._theme_btn.setDefault(False)
        self._theme_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._theme_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._theme_btn.clicked.connect(self._cycle_theme)
        footer.addWidget(self._theme_btn)

        self._tune_btn = QPushButton("Tune ▾")
        self._tune_btn.setObjectName("tuneBtn")
        self._tune_btn.setFixedHeight(32)
        self._tune_btn.setAutoDefault(False)
        self._tune_btn.setDefault(False)
        self._tune_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._tune_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tune_btn.clicked.connect(self._toggle_tune)
        footer.addWidget(self._tune_btn)
        root.addLayout(footer)

    def _build_tray(self) -> None:
        self._tray = QSystemTrayIcon(self)
        self._tray.activated.connect(self._on_tray_activated)

        menu = QMenu(self)
        self._tray_status_action = QAction("Status: Watching", self)
        self._tray_status_action.setEnabled(False)
        menu.addAction(self._tray_status_action)
        menu.addSeparator()

        self._tray_toggle_action = QAction("Pause", self)
        self._tray_toggle_action.triggered.connect(self.toggle_pause)
        menu.addAction(self._tray_toggle_action)

        show_action = QAction("Show Window", self)
        show_action.triggered.connect(self._show_window)
        menu.addAction(show_action)

        self._tray_autostart_action = QAction("Start with Windows", self)
        self._tray_autostart_action.setCheckable(True)
        self._tray_autostart_action.triggered.connect(self._set_autostart)
        menu.addAction(self._tray_autostart_action)

        self._tray_manual_action = QAction("Manual Trigger", self)
        self._tray_manual_action.setCheckable(True)
        self._tray_manual_action.triggered.connect(self._set_trigger_mode)
        menu.addAction(self._tray_manual_action)

        check_update_action = QAction("Check for Updates", self)
        check_update_action.triggered.connect(lambda: self.check_for_updates(manual=True))
        menu.addAction(check_update_action)

        menu.addSeparator()
        quit_action = QAction("Quit", self)
        quit_action.triggered.connect(self.quit_app)
        menu.addAction(quit_action)

        self._tray.setContextMenu(menu)
        self._tray.show()

    def _setup_timers(self) -> None:
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(250)
        self._poll_timer.timeout.connect(self._on_poll)
        self._poll_timer.start()

        self._step_timer = QTimer(self)
        self._step_timer.setInterval(16)
        self._step_timer.timeout.connect(self._on_step)

        self._update_init_timer = QTimer(self)
        self._update_init_timer.setSingleShot(True)
        self._update_init_timer.setInterval(4000)
        self._update_init_timer.timeout.connect(lambda: self.check_for_updates(manual=False))

        self._update_repeat_timer = QTimer(self)
        self._update_repeat_timer.setInterval(12 * 60 * 60 * 1000)
        self._update_repeat_timer.timeout.connect(lambda: self.check_for_updates(manual=False))

        if self._check_updates_enabled:
            self._update_init_timer.start()
            self._update_repeat_timer.start()

    def _make_seg_pair(self, left_text: str, right_text: str, on_left, on_right):
        frame = QFrame()
        frame.setObjectName("modeSeg")
        frame.setFixedHeight(36)
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(4)
        buttons = []
        for label, handler in ((left_text, on_left), (right_text, on_right)):
            btn = QPushButton(label)
            btn.setObjectName("segBtn")
            btn.setFixedHeight(28)
            btn.setAutoDefault(False)
            btn.setDefault(False)
            btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(handler)
            layout.addWidget(btn, 1)
            buttons.append(btn)
        return buttons[0], buttons[1], frame

    def _load_settings(self) -> None:
        self._still_mode = self._settings.value("still_mode", True, type=bool)
        manual_mode = self._settings.value("manual_mode", False, type=bool)
        self._tracker.set_manual_mode(manual_mode)
        if manual_mode:
            self._still_mode = True
        idle_wait = self._settings.value("idle_wait", 15, type=int)
        interval = self._settings.value("interval", 8, type=int)
        circle_radius = self._settings.value("circle_radius", 28, type=int)
        hotkey_idx = self._settings.value("hotkey_idx", 0, type=int)
        self._idle_spin.setValue(max(3, min(600, idle_wait)))
        self._interval_spin.setValue(max(2, min(300, interval)))
        self._radius_spin.setValue(max(8, min(150, circle_radius)))
        saved_theme = self._settings.value("theme", "rainbow", type=str)
        self._theme_key = saved_theme if saved_theme in THEME_PRESETS else "rainbow"
        self._hotkey_idx = hotkey_idx if 0 <= hotkey_idx < len(HOTKEY_PRESETS) else 0

    def _save_settings(self) -> None:
        self._settings.setValue("still_mode", self._still_mode)
        self._settings.setValue("manual_mode", self._tracker.manual_mode)
        self._settings.setValue("idle_wait", self._idle_spin.value())
        self._settings.setValue("interval", self._interval_spin.value())
        self._settings.setValue("circle_radius", self._radius_spin.value())
        self._settings.setValue("theme", self._theme_key)
        self._settings.setValue("hotkey_idx", self._hotkey_idx)

    def _apply_theme_ui(self) -> None:
        self.setStyleSheet(build_stylesheet(self._theme_key))
        label = THEME_PRESETS[self._theme_key][0]
        self._theme_btn.setIcon(make_swatch_icon(self._theme_key, 14))
        self._theme_btn.setToolTip(f"Color: {label} (click to switch)")
        for key, btn in self._swatch_btns.items():
            selected = key == self._theme_key
            if btn.property("selected") != selected:
                btn.setProperty("selected", selected)
                btn.style().unpolish(btn)
                btn.style().polish(btn)

    def _set_theme(self, theme_key: str) -> None:
        if theme_key not in THEME_PRESETS:
            return
        self._theme_key = theme_key
        self._apply_theme_ui()
        self._save_settings()
        self._refresh_ui(idle_ms=get_idle_info()[0])

    def _cycle_theme(self) -> None:
        keys = list(THEME_PRESETS)
        next_idx = (keys.index(self._theme_key) + 1) % len(keys)
        self._set_theme(keys[next_idx])

    def _open_feedback(self) -> None:
        QDesktopServices.openUrl(QUrl(f"mailto:{FEEDBACK_EMAIL}?subject=InfMouse%20v{APP_VERSION}%20Feedback"))

    def check_for_updates(self, manual: bool = False) -> None:
        """Query GitHub Releases in the background and emit results onto the GUI thread."""
        if self._quitting or self._checking_updates:
            return
        self._checking_updates = True

        def _worker() -> None:
            release: ReleaseInfo | None = None
            failed = False
            try:
                release = fetch_latest_github_release()
            except Exception:
                failed = True
            if not self._quitting:
                self._update_check_ready.emit(release, manual, failed)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_update_check_ready(self, release: object, manual: bool, failed: bool) -> None:
        self._checking_updates = False
        if self._quitting:
            return
        if isinstance(release, ReleaseInfo):
            skipped = self._settings.value("skipped_version", "", type=str)
            if not manual and skipped == release.version:
                return
            self._show_update_popup(release)
        elif manual:
            msg = "Could not check GitHub Releases right now." if failed else f"You are running the latest version (v{APP_VERSION})."
            self._tray.showMessage("InfMouse Updates", msg, QSystemTrayIcon.MessageIcon.Information, 3000)

    def _show_update_popup(self, release: ReleaseInfo) -> None:
        if self._update_dialog is not None and self._update_dialog.isVisible():
            self._update_dialog.raise_()
            self._update_dialog.activateWindow()
            return
        self._active_release = release
        self._download_cancelled = False
        dlg = UpdateDialog(release, self.windowIcon(), self.styleSheet(), self if self.isVisible() else None)

        def _on_update_clicked() -> None:
            if not release.is_setup_exe:
                QDesktopServices.openUrl(QUrl(release.download_url))
                dlg.accept()
                return
            if dlg._update_btn.text() == "Open GitHub":
                QDesktopServices.openUrl(QUrl(release.download_url))
                dlg.accept()
                return
            self._start_in_app_update(release, dlg)

        def _on_skip_clicked() -> None:
            self._settings.setValue("skipped_version", release.version)
            dlg.reject()

        def _on_later_clicked() -> None:
            if self._downloading_update:
                self._download_cancelled = True
            dlg.reject()

        def _on_finished(_result: int) -> None:
            if self._downloading_update:
                self._download_cancelled = True
            self._update_dialog = None

        dlg._update_btn.clicked.connect(_on_update_clicked)
        dlg._skip_btn.clicked.connect(_on_skip_clicked)
        dlg._later_btn.clicked.connect(_on_later_clicked)
        dlg.finished.connect(_on_finished)
        self._update_dialog = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _start_in_app_update(self, release: ReleaseInfo, dlg: UpdateDialog) -> None:
        if self._downloading_update:
            return
        self._downloading_update = True
        self._download_cancelled = False
        dlg._update_btn.setEnabled(False)
        dlg._update_btn.setText("Downloading...")
        dlg._skip_btn.setEnabled(False)
        dlg._later_btn.setText("Cancel")
        dlg.set_progress(0, release.size)

        def _worker() -> None:
            try:
                path = download_release_installer(
                    release,
                    on_progress=lambda d, t: self._update_download_progress.emit(d, t) if not self._quitting else None,
                    is_cancelled=lambda: self._quitting or self._download_cancelled,
                )
                err = ""
            except Exception as exc:
                path, err = "", str(exc) or "Download failed"
            if not self._quitting:
                self._update_download_done.emit(path, err)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_download_progress(self, done: int, total: int) -> None:
        if self._update_dialog is not None and self._downloading_update:
            self._update_dialog.set_progress(done, total)

    def _on_download_done(self, installer_path: str, error_msg: str) -> None:
        self._downloading_update = False
        if self._quitting:
            return
        dlg = self._update_dialog
        if error_msg or not installer_path:
            if dlg is not None and not self._download_cancelled:
                dlg._status_lbl.setText(f"Update failed: {error_msg}. You can download manually from GitHub.")
                dlg._progress.hide()
                dlg._update_btn.setText("Open GitHub")
                dlg._update_btn.setEnabled(True)
                dlg._skip_btn.setEnabled(True)
                dlg._later_btn.setText("Close")
                dlg.adjustSize()
            return
        if dlg is not None:
            dlg._progress.setRange(0, 0)
            dlg._status_lbl.setText("Installing update and restarting InfMouse...")
            dlg._later_btn.setEnabled(False)
            dlg.adjustSize()
        QApplication.processEvents()
        launch_silent_update(installer_path, get_installed_relaunch_exe())
        self.quit_app()

    def _init_autostart(self) -> None:
        cmd = get_startup_command(__file__)
        if getattr(sys, "frozen", False):
            if not self._settings.contains("autostart_initialized"):
                set_autostart_enabled(True, command=cmd, subkey=self._startup_subkey)
                self._settings.setValue("autostart_initialized", True)
            elif is_autostart_enabled(subkey=self._startup_subkey):
                set_autostart_enabled(True, command=cmd, subkey=self._startup_subkey)
        self._sync_autostart_ui()

    def _sync_autostart_ui(self) -> None:
        enabled = is_autostart_enabled(subkey=self._startup_subkey)
        self._startup_chk.setChecked(enabled)
        self._tray_autostart_action.setChecked(enabled)

    def _set_autostart(self, enabled: bool) -> None:
        set_autostart_enabled(
            enabled,
            command=get_startup_command(__file__),
            subkey=self._startup_subkey,
        )
        self._settings.setValue("autostart_initialized", True)
        self._sync_autostart_ui()

    def _current_hotkey_label(self) -> str:
        return HOTKEY_PRESETS[self._hotkey_idx][0] if self._hotkey_registered else "No hotkey"

    def _register_initial_hotkey(self) -> None:
        order = [self._hotkey_idx] + [i for i in range(len(HOTKEY_PRESETS)) if i != self._hotkey_idx]
        for idx in order:
            _, mods, vk = HOTKEY_PRESETS[idx]
            if register_hotkey(self._hwnd, HOTKEY_ID, mods, vk):
                self._hotkey_idx = idx
                self._hotkey_registered = True
                return
        self._hotkey_registered = False

    def _cycle_hotkey(self) -> None:
        unregister_hotkey(self._hwnd, HOTKEY_ID)
        self._hotkey_registered = False
        for step in range(1, len(HOTKEY_PRESETS) + 1):
            idx = (self._hotkey_idx + step) % len(HOTKEY_PRESETS)
            _, mods, vk = HOTKEY_PRESETS[idx]
            if register_hotkey(self._hwnd, HOTKEY_ID, mods, vk):
                self._hotkey_idx = idx
                self._hotkey_registered = True
                self._save_settings()
                break
        self._refresh_ui(idle_ms=get_idle_info()[0])

    def _toggle_tune(self) -> None:
        visible = not self._tune_card.isVisible()
        self._tune_card.setVisible(visible)
        self._tune_btn.setText("Tune ▴" if visible else "Tune ▾")
        self.adjustSize()

    def _set_mode(self, still: bool) -> None:
        if self._tracker.manual_mode and not still:
            return
        self._still_mode = still
        if still:
            self._abort_motion()
        self._save_settings()
        self._refresh_ui(idle_ms=get_idle_info()[0])

    def _set_trigger_mode(self, manual: bool) -> None:
        if manual:
            self._still_mode = True
            self._abort_motion()
        new_state = self._tracker.set_manual_mode(manual)
        if new_state != MoverState.ACTIVE:
            self._abort_motion()
            self._sync_keep_awake(False)
            self._input_blocked = False
        self._save_settings()
        self._refresh_ui(idle_ms=get_idle_info()[0])

    def _is_still_mode(self) -> bool:
        return self._still_mode

    def _sync_keep_awake(self, active: bool) -> None:
        if active != self._awake_flag:
            set_keep_awake(active)
            self._awake_flag = active

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            if self.isVisible():
                self.hide()
            else:
                self._show_window()

    def _show_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def toggle_pause(self) -> None:
        if self._session_locked:
            return
        now_ms = int(time.monotonic() * 1000)
        _, input_tick = get_idle_info()
        new_state = self._tracker.toggle_pause(
            now_ms=now_ms,
            cursor_pos=get_cursor_pos(),
            input_tick=input_tick,
        )
        self._input_blocked = False
        if new_state == MoverState.PAUSED:
            self._abort_motion()
            self._sync_keep_awake(False)
            self._refresh_ui(idle_ms=get_idle_info()[0])
        elif new_state == MoverState.ACTIVE:
            self._on_poll()
        else:
            self._refresh_ui(idle_ms=get_idle_info()[0])

    def on_session_lock_changed(self, locked: bool) -> None:
        """Stop keep-awake when Windows locks and restore previous state on unlock."""
        if locked:
            if self._session_locked:
                return
            self._session_locked = True
            self._resume_on_unlock = self._tracker.state
            self._abort_motion()
            self._sync_keep_awake(False)
            self._input_blocked = False
            self._tracker.state = MoverState.PAUSED
            self._tracker.anchor = None
            self._refresh_ui(idle_ms=0)
            return

        if not self._session_locked:
            return
        self._session_locked = False
        prev = self._resume_on_unlock
        self._resume_on_unlock = None
        if prev in (MoverState.WATCHING, MoverState.ACTIVE):
            if self._tracker.manual_mode:
                if prev == MoverState.ACTIVE:
                    now_ms = int(time.monotonic() * 1000)
                    _, input_tick = get_idle_info()
                    self._tracker._activate(now_ms, get_cursor_pos(), input_tick)
                    self._on_poll()
                    return
            else:
                self._tracker.state = MoverState.WATCHING
                self._tracker.anchor = None
        self._refresh_ui(idle_ms=get_idle_info()[0])

    def _abort_motion(self) -> None:
        self._step_timer.stop()
        self._pending_path.clear()
        self._expected_step_pos = None

    def _on_poll(self) -> None:
        if self._step_timer.isActive() or self._session_locked:
            return

        now_ms = int(time.monotonic() * 1000)
        idle_ms, input_tick = get_idle_info()
        cursor_pos = get_cursor_pos()

        should_move = self._tracker.evaluate(
            now_ms=now_ms,
            idle_ms=idle_ms,
            input_tick=input_tick,
            cursor_pos=cursor_pos,
            idle_threshold_s=float(self._idle_spin.value()),
        )
        if self._tracker.state != MoverState.ACTIVE:
            self._input_blocked = False
        self._sync_keep_awake(self._tracker.state == MoverState.ACTIVE)

        if should_move and self._tracker.anchor is not None:
            if self._still_mode:
                if send_zero_move():
                    self._input_blocked = False
                    _, after_tick = get_idle_info()
                    self._tracker.note_self_move_finished(
                        now_ms=now_ms,
                        cursor_pos=get_cursor_pos(),
                        input_tick=after_tick,
                        base_interval_s=float(self._interval_spin.value()),
                        rng=self._rng,
                    )
                    self._hero_btn.trigger_ping_bounce()
                    idle_ms = 0
                else:
                    self._input_blocked = True
                    self._tracker.next_move_at_ms = now_ms + 2000
            else:
                bounds = get_monitor_bounds_at(cursor_pos[0], cursor_pos[1])
                steps = self._rng.randint(24, 34)
                self._pending_path = generate_circle_path(
                    cursor_pos,
                    radius=self._radius_spin.value(),
                    bounds=bounds,
                    steps=steps,
                    rng=self._rng,
                )
                self._expected_step_pos = cursor_pos
                self._step_timer.start()

        self._refresh_ui(idle_ms=idle_ms)

    def _on_step(self) -> None:
        if self._tracker.state != MoverState.ACTIVE or not self._pending_path:
            self._abort_motion()
            return

        cur = get_cursor_pos()
        if self._expected_step_pos is not None:
            if abs(cur[0] - self._expected_step_pos[0]) > 8 or abs(cur[1] - self._expected_step_pos[1]) > 8:
                self._abort_motion()
                if self._tracker.manual_mode:
                    self._tracker.anchor = cur
                    self._tracker.last_known_pos = cur
                    self._tracker.next_move_at_ms = int(time.monotonic() * 1000) + 2000
                else:
                    self._tracker.cancel_active_to_watching()
                self._refresh_ui(idle_ms=get_idle_info()[0])
                return

        next_pt = self._pending_path.pop(0)
        if not move_mouse_to(next_pt[0], next_pt[1]):
            self._abort_motion()
            self._input_blocked = True
            self._tracker.next_move_at_ms = int(time.monotonic() * 1000) + 2000
            self._refresh_ui(idle_ms=get_idle_info()[0])
            return
        self._input_blocked = False
        self._expected_step_pos = next_pt
        if self._tracker.anchor is not None:
            self._hero_btn.push_offset(
                next_pt[0] - self._tracker.anchor[0],
                next_pt[1] - self._tracker.anchor[1],
                max_drift=float(max(10, self._radius_spin.value() * 2)),
            )

        if not self._pending_path:
            self._step_timer.stop()
            self._expected_step_pos = None
            now_ms = int(time.monotonic() * 1000)
            _, input_tick = get_idle_info()
            self._tracker.note_self_move_finished(
                now_ms=now_ms,
                cursor_pos=get_cursor_pos(),
                input_tick=input_tick,
                base_interval_s=float(self._interval_spin.value()),
                rng=self._rng,
            )
            self._hero_btn.trigger_ping_bounce()
            self._refresh_ui(idle_ms=0)

    def _refresh_ui(self, idle_ms: int) -> None:
        state = self._tracker.state
        hotkey = self._current_hotkey_label()
        wait_s = self._idle_spin.value()
        moves = self._tracker.moves_done
        unit = ("ping" if moves == 1 else "pings") if self._still_mode else ("move" if moves == 1 else "moves")

        if self._session_locked:
            idle_ratio = 0.0
            self._hero_title.setText("Session locked")
            self._hero_sub.setText("Stopped until you unlock")
            tray_state = "Locked"
            toggle_text = "Locked"
            badge_key, badge_text, dial_accent = "locked", "● Locked", "#fb7185"
        elif state == MoverState.ACTIVE:
            idle_ratio = 1.0
            self._hero_title.setText("Keeping PC awake")
            mode_suffix = " (Manual)" if self._tracker.manual_mode else ""
            if self._input_blocked:
                self._hero_sub.setText("OS blocked input · retrying")
                tray_state = "Active (OS blocked)"
            elif self._step_timer.isActive():
                self._hero_sub.setText(f"Gliding gently · {moves} {unit}")
                tray_state = f"Active{mode_suffix}"
            else:
                rem_s = max(0, (self._tracker.next_move_at_ms - int(time.monotonic() * 1000) + 999) // 1000)
                self._hero_sub.setText(f"{moves} {unit} · next in {rem_s}s")
                tray_state = f"Active{mode_suffix}"
            toggle_text = "Stop" if self._tracker.manual_mode else "Pause"
            badge_key, badge_text, dial_accent = "active", "● Awake", "#34d399"
        elif state == MoverState.WATCHING:
            idle_ratio = min(1.0, idle_ms / max(1, wait_s * 1000))
            rem_wait = max(0, wait_s - idle_ms // 1000)
            self._hero_title.setText("Watching for idle")
            self._hero_sub.setText(f"Starts in {rem_wait}s · tap orb to pause")
            tray_state = "Watching"
            toggle_text = "Pause"
            badge_key, badge_text, dial_accent = "watching", "● Watching", "#38bdf8"
        elif self._tracker.manual_mode:
            idle_ratio = 0.0
            self._hero_title.setText("Manual standby")
            self._hero_sub.setText("Tap orb or press hotkey to start")
            tray_state = "Manual standby"
            toggle_text = "Start"
            badge_key, badge_text, dial_accent = "manual", "● Manual", "#f59e0b"
        else:
            idle_ratio = 0.0
            self._hero_title.setText("Sleeping")
            self._hero_sub.setText("Tap orb or press hotkey to wake")
            tray_state = "Paused"
            toggle_text = "Resume"
            badge_key, badge_text, dial_accent = "paused", "● Paused", "#64748b"

        self._hero_btn.set_status(
            state,
            idle_ratio,
            self._still_mode,
            accent_hex=dial_accent,
            theme=self._theme_key,
            locked=self._session_locked,
        )
        if self._status_pill.property("badgeState") != badge_key:
            self._status_pill.setProperty("badgeState", badge_key)
            self._status_pill.style().unpolish(self._status_pill)
            self._status_pill.style().polish(self._status_pill)
        if self._status_pill.text() != badge_text:
            self._status_pill.setText(badge_text)
            self._status_pill.updateGeometry()

        # Re-polish segmented buttons when active property changes.
        manual = self._tracker.manual_mode
        for btn, active in (
            (self._still_btn, self._still_mode),
            (self._move_btn, not self._still_mode),
            (self._auto_btn, not manual),
            (self._manual_btn, manual),
        ):
            if btn.property("active") != active:
                btn.setProperty("active", active)
                btn.style().unpolish(btn)
                btn.style().polish(btn)

        self._idle_spin.setEnabled(not manual)
        self._move_btn.setEnabled(not manual)
        self._move_btn.setToolTip("Gentle Move is only available in Auto mode" if manual else "")
        self._radius_spin.setEnabled(not self._still_mode and not manual)
        self._tray_manual_action.setChecked(manual)
        self._hotkey_btn.setText(hotkey)
        self._hotkey_btn.setToolTip(
            "Global pause/resume hotkey (click to switch)"
            if self._hotkey_registered
            else "No global hotkey available (click to retry)"
        )
        self._tray_toggle_action.setEnabled(not self._session_locked)
        self._tray_toggle_action.setText(f"{toggle_text} ({hotkey})" if self._hotkey_registered else toggle_text)
        self._tray_status_action.setText(f"Status: {tray_state}")
        self._tray.setToolTip(
            f"InfMouse — {tray_state} [{hotkey}]" if self._hotkey_registered else f"InfMouse — {tray_state}"
        )

        self._apply_state_icons(state)

    def _apply_state_icons(self, state: MoverState, force: bool = False) -> None:
        if state == self._last_icon_state and not force:
            return
        icon = make_tray_icon(state)
        self._tray.setIcon(icon)
        self.setWindowIcon(icon)
        app = QApplication.instance()
        if app is not None:
            app.setWindowIcon(icon)
        _, _, desc = TASKBAR_BADGE_COLORS[state]
        hicon = int(make_taskbar_overlay_image(state).toHICON())
        self._taskbar_overlay.set_overlay_icon(self._hwnd, hicon, desc)
        self._last_icon_state = state

    def on_taskbar_created(self) -> None:
        """Re-apply tray and taskbar icons when Explorer creates/rebuilds the taskbar."""
        if not self._tray.isVisible():
            self._tray.show()
        self._apply_state_icons(self._tracker.state, force=True)

    def showEvent(self, event) -> None:  # noqa: N802 (Qt override)
        super().showEvent(event)
        self._apply_state_icons(self._tracker.state, force=True)

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt override)
        if self._quitting:
            event.accept()
            return
        event.ignore()
        self.hide()
        if not self._tray_notified:
            self._tray_notified = True
            hint = (
                f"Press {self._current_hotkey_label()} anytime to pause or resume."
                if self._hotkey_registered
                else "Click the tray icon anytime to show or pause."
            )
            self._tray.showMessage(
                "InfMouse is running in the tray",
                hint,
                QSystemTrayIcon.MessageIcon.Information,
                2500,
            )

    def quit_app(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        self._download_cancelled = True
        self._abort_motion()
        self._hero_btn._fx_timer.stop()
        self._poll_timer.stop()
        self._update_init_timer.stop()
        self._update_repeat_timer.stop()
        if self._update_dialog is not None:
            self._update_dialog.close()
            self._update_dialog = None
        self._sync_keep_awake(False)
        unregister_hotkey(self._hwnd, HOTKEY_ID)
        unregister_session_notification(self._hwnd)
        self._taskbar_overlay.dispose()
        self._tray.hide()
        QApplication.quit()


def _handle_instance_ping(server: QLocalServer, on_show) -> None:
    while server.hasPendingConnections():
        conn = server.nextPendingConnection()
        if conn is not None:
            conn.close()
    on_show()


def _acquire_single_instance(on_show, server_name: str = SINGLE_INSTANCE_KEY) -> QLocalServer | None:
    sock = QLocalSocket()
    sock.connectToServer(server_name)
    if sock.waitForConnected(150):
        sock.write(b"show")
        sock.waitForBytesWritten(150)
        sock.disconnectFromServer()
        return None
    QLocalServer.removeServer(server_name)
    server = QLocalServer()
    if server.listen(server_name):
        server.newConnection.connect(lambda: _handle_instance_ping(server, on_show))
    return server


def main() -> int:
    set_app_user_model_id(APP_USER_MODEL_ID)
    app = QApplication(sys.argv)
    app.setApplicationName("InfMouse")
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName(APP_AUTHOR)
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)

    holder: list[InfMouseWindow] = []
    server = _acquire_single_instance(lambda: holder[0]._show_window() if holder else None)
    if server is None:
        return 0

    window = InfMouseWindow()
    holder.append(window)

    hotkey_filter = GlobalHotkeyFilter(
        window.toggle_pause,
        on_session_change=window.on_session_lock_changed,
        on_taskbar_created=window.on_taskbar_created,
        hwnd=window._hwnd,
    )
    app.installNativeEventFilter(hotkey_filter)
    app.aboutToQuit.connect(lambda: (server.close(), window.quit_app()))

    if "--minimized" not in sys.argv[1:] and "--tray" not in sys.argv[1:]:
        window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
