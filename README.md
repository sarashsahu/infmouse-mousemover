<img src="assets/logo.png" width="76" alt="InfMouse logo" />

# InfMouse

A lightweight Windows desktop and system-tray utility that keeps your session awake only when you step away.

## Release Notes

See [RELEASE_NOTES.md](RELEASE_NOTES.md) for the full **v2.2**, **v2.1** & **v2.0** changelog (in-app self-updater with SHA-256 verification & auto-relaunch, automated GitHub release CI, dark graphite UI overhaul, redesigned `45°`-tilted emblem, live taskbar overlay badges, `Auto`/`Manual` & circular `Gentle Move` modes, lock-screen auto-resume, and clean-upgrade dark installer).

## Features

- **Auto & Manual trigger modes** — `Auto` (default) watches `GetLastInputInfo` (`250 ms` poll) and yields immediately when you move the mouse (`> 3 px`) or type; `Manual` locks to **Keep Still** and runs only when you start/stop it from the orb, tray, or hotkey.
- **Keep Still mode (default)** — Resets the Windows idle timer with zero-displacement `SendInput` (`dx=0, dy=0`) and `SetThreadExecutionState` (`ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED`) without moving your cursor.
- **Gentle Move mode** — Optional smoothstep ease-in-out circular cursor paths (`24–34` steps at `16 ms` intervals) with configurable radius (`8–150 px`, default `28 px`), clamped to the current monitor via `MonitorFromPoint` + `GetMonitorInfoW`, always returning cleanly to the original cursor position with `±35%` interval jitter.
- **Global hotkey** — Pause or resume from anywhere using `Ctrl + Alt + M`, `Ctrl + Shift + M`, `Ctrl + Alt + P`, or `Ctrl + Shift + Space` (persists your choice; falls back cleanly to `No hotkey` if all presets are occupied).
- **UIPI / OS-block awareness** — Checks `SendInput` return values and surfaces `OS blocked input · retrying` instead of counting failed pings when an elevated window or lock screen blocks synthetic input.
- **Lock-screen pause & auto-resume** — Subscribes to Windows session notifications (`WM_WTSSESSION_CHANGE`); stops immediately when the PC locks (`WTS_SESSION_LOCK`) and resumes your previous active/watching state as soon as you unlock (`WTS_SESSION_UNLOCK`).
- **Live taskbar & tray status icons** — Updates both the system tray icon and Windows taskbar button (via explicit `AppUserModelID`, multi-DPI `16–64 px` icons, and `ITaskbarList3` overlay badges): sky-blue ring while **Watching**, bright emerald green while **Awake**, and muted slate while **Paused**, plus a custom dial with **6 dial colors** (`Prism`, `Emerald`, `Electric`, `Neon Rose`, `Solar`, `Ultraviolet`).
- **In-app GitHub auto-updater** — Checks `sarashsahu/infmouse-mousemover` GitHub Releases automatically (`4 s` after startup and every `12 h`, plus **Tray → Check for Updates**); clicking **Update Now** downloads the setup inside the app with live progress, verifies SHA-256 + PE signature/host integrity, installs silently, and relaunches InfMouse automatically.
- **System tray, persistence & single instance** — Remembers mode, timings, dial color, and hotkey via `QSettings`, minimizes to the tray on close, supports `--minimized` / **Start with Windows** (`HKCU\...\Run`), and raises the existing window if launched a second time.

## Quick Start

Requires **Windows 10 / 11** and **Python 3.10+**.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

To launch minimized to the system tray (also used by Windows startup):

```powershell
pythonw app.py --minimized
```

### Build standalone `.exe` and Windows installer

```powershell
pip install pyinstaller
pyinstaller --noconfirm --onefile --windowed --icon InfMouse.ico --version-file version_info.txt --name InfMouse app.py
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" installer.iss
```

This creates `dist\InfMouse.exe` (v2.2) and the dark-themed setup wizard `dist\InfMouseSetup.exe` (stops any running instance, removes any previous installed version automatically, adds Start Menu & Desktop shortcuts, optional Windows startup `--minimized`, and standard *Installed apps* uninstaller). On first launch, `InfMouse.exe` also registers `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` with `--minimized` (toggleable anytime from **Tune → Start with Windows** or the tray menu).

## Controls & Settings

| Control | Action / Range | Default |
| --- | --- | --- |
| **Infinity orb** | Toggle `Watching`/`Sleeping` (`Auto`) or `Start`/`Stop` (`Manual`) | `Watching` |
| **Keep Still / Gentle Move** | Switch between zero-move pings and circular glides (`Auto` only) | `Keep Still` |
| **Auto / Manual** | Idle-triggered auto wake vs. explicit manual start/stop | `Auto` |
| **Idle wait** (`Tune`) | `3–600 s` of inactivity before activating (`Auto` mode) | `15 s` |
| **Interval** (`Tune`) | `2–300 s` base cadence (`±35%` jitter) | `8 s` |
| **Circle radius** (`Tune`) | `8–150 px` loop radius (`Gentle Move` mode) | `28 px` |
| **Dial color** (Footer & `Tune`) | `Prism` (animated rainbow), `Emerald`, `Electric`, `Neon Rose`, `Solar`, `Ultraviolet` | `Prism` |
| **Hotkey chip** (bottom-left) | Cycle `HOTKEY_PRESETS` (or retry if `No hotkey`) | `Ctrl + Alt + M` |
| **Start with Windows** (`Tune` / Tray) | Register/remove `HKCU\...\Run` entry (`--minimized`) | `On` for `.exe` |
| **Feedback ↗** (`Tune`) | Open `mailto:sarashsahu.me@gmail.com` for improvements | `v2.0 · © 2026 sarashsahu` |
| **Tray / Close button** | Minimize to system tray (`Quit` exits completely) | — |

Settings are saved automatically via `QSettings("InfMouse", "InfMouse")` (Windows Registry under `HKCU\Software\InfMouse\InfMouse`).

## How It Works

```text
  [Watching] ──(idle_ms >= Idle wait)──▶ [Active]
      ▲                                     │
      └────(cursor > 3px or key tick)───────┘
                         │
            (Orb click / Global hotkey)
                         ▼
                     [Paused]
```

- While `Watching`, the outer ring fills toward your configured `Idle wait`.
- While `Active`, `SetThreadExecutionState` keeps the system and display awake and InfMouse sends either a zero-displacement mouse ping (`Keep Still`) or a circular glide back to the starting point (`Gentle Move`) every jittered interval.
- The moment you touch the mouse or keyboard, `IdleStateTracker` drops back to `Watching`.

## Code Snippets

### Track idle state transitions (`motion.py`)

```python
import random
from motion import IdleStateTracker, MoverState

tracker = IdleStateTracker()
rng = random.Random(42)

# Stay watching before threshold
assert not tracker.evaluate(
    now_ms=1000, idle_ms=5000, input_tick=100, cursor_pos=(500, 500), idle_threshold_s=15
)
assert tracker.state == MoverState.WATCHING

# Reach threshold -> becomes ACTIVE and requests first keep-awake action
assert tracker.evaluate(
    now_ms=2000, idle_ms=15000, input_tick=100, cursor_pos=(500, 500), idle_threshold_s=15
)
tracker.note_self_move_finished(
    now_ms=2250, cursor_pos=(520, 512), input_tick=200, base_interval_s=8, rng=rng
)

# User moves cursor > 3px -> immediately yields back to WATCHING
assert not tracker.evaluate(
    now_ms=2500, idle_ms=0, input_tick=200, cursor_pos=(540, 512), idle_threshold_s=15
)
assert tracker.state == MoverState.WATCHING
```

### Generate a monitor-clamped circular cursor path (`motion.py` + `win_input.py`)

```python
import random
from motion import generate_circle_path
from win_input import get_cursor_pos, get_monitor_bounds_at

rng = random.Random(7)
pos = get_cursor_pos()
bounds = get_monitor_bounds_at(*pos)  # (left, top, right, bottom) of current monitor
path = generate_circle_path(pos, radius=28, bounds=bounds, steps=28, rng=rng)
print(f"Start & End: {pos} -> {path[-1]} ({len(path)} steps)")
```

### Query Windows idle time & send a zero-move ping (`win_input.py`)

```python
from win_input import get_idle_info, send_zero_move, set_keep_awake

idle_ms, last_tick = get_idle_info()
print(f"OS idle: {idle_ms} ms (tick={last_tick})")

set_keep_awake(True)
ok = send_zero_move()  # False if blocked by UIPI (e.g. elevated window focused)
print("Ping sent:", ok)
set_keep_awake(False)
```

## Project Structure

- `app.py` — PyQt6 window, `MouseHeroButton` dial, live taskbar & tray icons, `CleanCheckBox`, GitHub Releases update checker, `QSettings` persistence, single-instance IPC, and native Win32 hotkey/session/taskbar filter
- `motion.py` — Smoothstep circular (`generate_circle_path`) & cubic Bezier path generators, `pick_natural_target`, and `IdleStateTracker`
- `win_input.py` — Win32 `ctypes` bindings (`GetLastInputInfo`, `MonitorFromPoint`, `GetMonitorInfoW`, `SendInput`, `SetThreadExecutionState`, `RegisterHotKey`, `WTSRegisterSessionNotification`, and `ITaskbarList3` `TaskbarOverlay`)
- `test_infmouse.py` — Unit and PyQt6 UI tests
- `installer.iss` / `version_info.txt` — Dark-themed Inno Setup 6 installer (`InfMouseSetup.exe`) and Windows PE version metadata
- `assets/logo.png`, `assets/wizard_banner.png`, `InfMouse.ico` — Circular logo, dark setup banner, and multi-resolution Windows icon
- `RELEASE_NOTES.md` — Changelog and release highlights for InfMouse v2.0
- `requirements.txt` — Python dependencies (`PyQt6`)

## Troubleshooting

- **`OS blocked input · retrying`**: Windows UIPI prevents a standard-privilege process from calling `SendInput` while an elevated (Administrator) window or the lock screen has focus. `SetThreadExecutionState` still prevents sleep/display-off, or you can run InfMouse from an elevated terminal if needed.
- **`No hotkey`**: All four preset shortcuts are already registered by other apps. Click the bottom-left hotkey chip to retry after freeing one.

## Tests

```powershell
python -m unittest -v
```

## Author & Feedback

Copyright © 2026 **sarashsahu** — suggestions and improvements: [sarashsahu.me@gmail.com](mailto:sarashsahu.me@gmail.com)
