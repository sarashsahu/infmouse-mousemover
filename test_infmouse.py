"""Unit and smoke tests for InfMouse motion, idle state, and Win32 bindings."""

from __future__ import annotations

import ctypes
import math
import os
import random
import sys
import tempfile
import unittest
from unittest import mock
import winreg

from motion import (
    IdleStateTracker,
    MoverState,
    generate_circle_path,
    generate_natural_path,
    pick_natural_target,
)
import win_input


class MotionAndStateTests(unittest.TestCase):
    def test_generate_natural_path_ends_at_target_and_is_smooth(self) -> None:
        rng = random.Random(42)
        path = generate_natural_path((100, 100), (140, 125), steps=16, rng=rng)
        self.assertGreater(len(path), 4)
        self.assertEqual(path[-1], (140, 125))
        for prev, curr in zip(path, path[1:]):
            self.assertNotEqual(prev, curr)

    def test_generate_circle_path_returns_to_origin_and_respects_bounds(self) -> None:
        rng = random.Random(11)
        bounds = (0, 0, 1919, 1079)
        for origin in ((500, 500), (15, 15)):
            path = generate_circle_path(origin, radius=30, bounds=bounds, margin=8, steps=28, rng=rng)
            self.assertGreater(len(path), 12)
            self.assertEqual(path[-1], origin)
            max_dist = max(math.hypot(px - origin[0], py - origin[1]) for px, py in path)
            self.assertGreater(max_dist, 40.0)
            self.assertLessEqual(max_dist, 62.0)
            for px, py in path[:-1]:
                self.assertGreaterEqual(px, bounds[0] + 8)
                self.assertLessEqual(px, bounds[2] - 8)
                self.assertGreaterEqual(py, bounds[1] + 8)
                self.assertLessEqual(py, bounds[3] - 8)

    def test_pick_natural_target_respects_bounds_and_drift(self) -> None:
        rng = random.Random(7)
        bounds = (-1920, 0, 1919, 1079)
        anchor = (-1915, 5)  # Near top-left edge of a secondary monitor
        for _ in range(20):
            target = pick_natural_target(anchor, anchor, bounds, max_drift=45, margin=24, rng=rng)
            self.assertGreaterEqual(target[0], bounds[0] + 24)
            self.assertLessEqual(target[0], bounds[2] - 24)
            self.assertGreaterEqual(target[1], bounds[1] + 24)
            self.assertLessEqual(target[1], bounds[3] - 24)
            self.assertLessEqual(math.hypot(target[0] - anchor[0], target[1] - anchor[1]), 90)

    def test_idle_tracker_transitions_and_user_takeover(self) -> None:
        rng = random.Random(1)
        tracker = IdleStateTracker()

        # Not idle yet -> stay watching.
        self.assertFalse(tracker.evaluate(1000, idle_ms=5000, input_tick=100, cursor_pos=(500, 500), idle_threshold_s=15))
        self.assertEqual(tracker.state, MoverState.WATCHING)

        # Idle threshold reached -> active and triggers move.
        self.assertTrue(tracker.evaluate(2000, idle_ms=15000, input_tick=100, cursor_pos=(500, 500), idle_threshold_s=15))
        self.assertEqual(tracker.state, MoverState.ACTIVE)
        self.assertEqual(tracker.anchor, (500, 500))

        tracker.note_self_move_finished(now_ms=2300, cursor_pos=(520, 512), input_tick=200, base_interval_s=8, rng=rng)
        self.assertEqual(tracker.moves_done, 1)

        # Latching tick within 150ms without cursor movement does not cancel active mode.
        self.assertFalse(tracker.evaluate(2400, idle_ms=50, input_tick=205, cursor_pos=(520, 512), idle_threshold_s=15))
        self.assertEqual(tracker.state, MoverState.ACTIVE)

        # Keyboard input (tick changes after grace window) cancels back to watching.
        self.assertFalse(tracker.evaluate(2700, idle_ms=10, input_tick=250, cursor_pos=(520, 512), idle_threshold_s=15))
        self.assertEqual(tracker.state, MoverState.WATCHING)
        self.assertIsNone(tracker.anchor)

    def test_mouse_takeover_and_pause(self) -> None:
        tracker = IdleStateTracker()
        tracker.evaluate(1000, idle_ms=15000, input_tick=100, cursor_pos=(300, 300), idle_threshold_s=15)
        tracker.note_self_move_finished(1300, (315, 310), 150, 8, random.Random(2))

        # User moves mouse > 3px -> cancels active mode immediately.
        self.assertFalse(tracker.evaluate(1350, idle_ms=0, input_tick=150, cursor_pos=(340, 310), idle_threshold_s=15))
        self.assertEqual(tracker.state, MoverState.WATCHING)

        # Pause disables activation even at high idle time.
        self.assertEqual(tracker.toggle_pause(), MoverState.PAUSED)
        self.assertFalse(tracker.evaluate(2000, idle_ms=60000, input_tick=150, cursor_pos=(340, 310), idle_threshold_s=15))
        self.assertEqual(tracker.toggle_pause(), MoverState.WATCHING)

    def test_manual_mode_trigger_and_persistence(self) -> None:
        tracker = IdleStateTracker()
        self.assertEqual(tracker.set_manual_mode(True), MoverState.PAUSED)
        # Never auto-activates on high idle time in manual mode.
        self.assertFalse(tracker.evaluate(1000, idle_ms=90_000, input_tick=100, cursor_pos=(100, 100), idle_threshold_s=15))
        self.assertEqual(tracker.state, MoverState.PAUSED)

        # Manual toggle starts ACTIVE immediately and stays ACTIVE despite user input.
        self.assertEqual(tracker.toggle_pause(now_ms=2000, cursor_pos=(100, 100), input_tick=100), MoverState.ACTIVE)
        self.assertTrue(tracker.evaluate(2000, idle_ms=0, input_tick=100, cursor_pos=(100, 100), idle_threshold_s=15))
        tracker.note_self_move_finished(2200, (100, 100), 105, 8, random.Random(3))
        self.assertFalse(tracker.evaluate(2500, idle_ms=0, input_tick=199, cursor_pos=(250, 260), idle_threshold_s=15))
        self.assertEqual(tracker.state, MoverState.ACTIVE)
        self.assertEqual(tracker.anchor, (250, 260))

        # Manual toggle stops back to PAUSED; switching back to Auto returns to WATCHING.
        self.assertEqual(tracker.toggle_pause(now_ms=2600, cursor_pos=(250, 260), input_tick=199), MoverState.PAUSED)
        self.assertEqual(tracker.set_manual_mode(False), MoverState.WATCHING)


class WinInputSanityTests(unittest.TestCase):
    def test_win32_structs_and_readonly_queries(self) -> None:
        self.assertEqual(ctypes.sizeof(win_input.INPUT), 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)
        idle_ms, tick = win_input.get_idle_info()
        self.assertGreaterEqual(idle_ms, 0)
        self.assertIsInstance(tick, int)

        x, y = win_input.get_cursor_pos()
        self.assertIsInstance(x, int)
        self.assertIsInstance(y, int)

        left, top, right, bottom = win_input.get_virtual_screen_bounds()
        self.assertLess(left, right)
        self.assertLess(top, bottom)
        m_left, m_top, m_right, m_bottom = win_input.get_monitor_bounds_at(x, y)
        self.assertLess(m_left, m_right)
        self.assertLess(m_top, m_bottom)
        self.assertTrue(win_input.set_keep_awake(True))
        self.assertTrue(win_input.set_keep_awake(False))


class WindowUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from PyQt6.QtWidgets import QApplication

        cls._qt_app = QApplication.instance() or QApplication([])
        cls._qt_app.setStyle("Fusion")

    def _make_window(self, settings_path: str, startup_subkey: str | None = None, check_updates: bool = False):
        from PyQt6.QtCore import QSettings
        import app as infmouse_app

        settings = QSettings(settings_path, QSettings.Format.IniFormat)
        subkey = startup_subkey or f"Software\\InfMouseTest_{os.getpid()}"
        return infmouse_app, infmouse_app.InfMouseWindow(
            settings=settings,
            startup_subkey=subkey,
            check_updates=check_updates,
        )

    def test_window_widgets_and_state_rendering(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            settings_path = os.path.join(tmpdir, "infmouse.ini")
            infmouse_app, window = self._make_window(settings_path)
            try:
                self.assertTrue(window._is_still_mode())
                self.assertFalse(window.windowIcon().isNull())
                watching_key = window.windowIcon().pixmap(64, 64).cacheKey()
                self.assertTrue(window._tune_card.isHidden())
                window._tune_btn.click()
                self.assertFalse(window._tune_card.isHidden())

                self.assertEqual(window._idle_spin.value(), 15)
                window._idle_spin._plus.click()
                self.assertEqual(window._idle_spin.value(), 16)
                window._idle_spin._minus.click()
                self.assertEqual(window._idle_spin.value(), 15)

                window._tracker.state = MoverState.ACTIVE
                window._tracker.moves_done = 2
                window._refresh_ui(idle_ms=0)
                active_key = window.windowIcon().pixmap(64, 64).cacheKey()
                self.assertNotEqual(watching_key, active_key)
                self.assertEqual(window._hero_title.text(), "Keeping PC awake")
                self.assertIn("2 pings", window._hero_sub.text())
                self.assertFalse(window._step_timer.isActive())

                window._move_btn.click()
                self.assertFalse(window._is_still_mode())
                window._hero_btn.push_offset(20, -15)
                window._refresh_ui(idle_ms=0)
                self.assertIn("2 moves", window._hero_sub.text())
                self.assertFalse(window.grab().isNull())

                window._hero_btn.click()
                self.assertEqual(window._hero_title.text(), "Sleeping")

                self.assertIn(f"v{infmouse_app.APP_VERSION}", window._about_label.text())
                self.assertIn("sarashsahu", window._about_label.text())
                with mock.patch("PyQt6.QtGui.QDesktopServices.openUrl") as open_url:
                    window._feedback_btn.click()
                open_url.assert_called_once()
                self.assertIn("mailto:sarashsahu.me@gmail.com", open_url.call_args.args[0].toString())
            finally:
                window.quit_app()

    def test_settings_persistence_and_close_to_tray(self) -> None:
        from PyQt6.QtGui import QCloseEvent

        with tempfile.TemporaryDirectory() as tmpdir:
            settings_path = os.path.join(tmpdir, "infmouse.ini")
            _, win1 = self._make_window(settings_path)
            try:
                self.assertTrue(win1._is_still_mode())
                self.assertFalse(win1._radius_spin.isEnabled())
                win1._move_btn.click()
                self.assertTrue(win1._radius_spin.isEnabled())
                win1._idle_spin.setValue(25)
                win1._interval_spin.setValue(12)
                win1._radius_spin.setValue(42)
                self.assertEqual(win1._theme_key, "rainbow")
                win1._theme_btn.click()
                self.assertEqual(win1._theme_key, "mint")
                win1._swatch_btns["rose"].click()
                self.assertEqual(win1._theme_key, "rose")
                self.assertTrue(win1._swatch_btns["rose"].property("selected"))

                win1.show()
                ev = QCloseEvent()
                win1.closeEvent(ev)
                self.assertFalse(ev.isAccepted())
                self.assertFalse(win1.isVisible())
            finally:
                win1.quit_app()

            _, win2 = self._make_window(settings_path)
            try:
                self.assertFalse(win2._is_still_mode())
                self.assertEqual(win2._idle_spin.value(), 25)
                self.assertEqual(win2._interval_spin.value(), 12)
                self.assertEqual(win2._radius_spin.value(), 42)
                self.assertEqual(win2._theme_key, "rose")
                self.assertTrue(win2._swatch_btns["rose"].property("selected"))
            finally:
                win2.quit_app()

    def test_send_input_failure_and_hotkey_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            settings_path = os.path.join(tmpdir, "infmouse.ini")
            infmouse_app, window = self._make_window(settings_path)
            try:
                with mock.patch.object(infmouse_app, "get_idle_info", return_value=(16_000, 100)), \
                     mock.patch.object(infmouse_app, "get_cursor_pos", return_value=(500, 500)), \
                     mock.patch.object(infmouse_app, "send_zero_move", return_value=False):
                    window._on_poll()
                self.assertTrue(window._input_blocked)
                self.assertEqual(window._tracker.moves_done, 0)
                self.assertIn("OS blocked input", window._hero_sub.text())

                # Recovery on successful ping clears blocked state.
                window._tracker.next_move_at_ms = 0
                with mock.patch.object(infmouse_app, "get_idle_info", return_value=(16_000, 100)), \
                     mock.patch.object(infmouse_app, "get_cursor_pos", return_value=(500, 500)), \
                     mock.patch.object(infmouse_app, "send_zero_move", return_value=True):
                    window._on_poll()
                self.assertFalse(window._input_blocked)
                self.assertEqual(window._tracker.moves_done, 1)

                # Gentle Move failure aborts glide without leaving ACTIVE state.
                window._move_btn.click()
                window._pending_path = [(510, 510), (520, 520)]
                window._expected_step_pos = (500, 500)
                with mock.patch.object(infmouse_app, "get_cursor_pos", return_value=(500, 500)), \
                     mock.patch.object(infmouse_app, "get_idle_info", return_value=(16_000, 100)), \
                     mock.patch.object(infmouse_app, "move_mouse_to", return_value=False):
                    window._on_step()
                self.assertTrue(window._input_blocked)
                self.assertEqual(window._pending_path, [])
                self.assertEqual(window._tracker.state, MoverState.ACTIVE)

                # All hotkeys failing reports "No hotkey" instead of a stale preset.
                with mock.patch.object(infmouse_app, "register_hotkey", return_value=False), \
                     mock.patch.object(infmouse_app, "unregister_hotkey"):
                    window._cycle_hotkey()
                self.assertFalse(window._hotkey_registered)
                self.assertEqual(window._hotkey_btn.text(), "No hotkey")
            finally:
                window.quit_app()

    def test_single_instance_ipc_handoff(self) -> None:
        import app as infmouse_app

        shown = []
        pipe_name = f"InfMouseTest_{os.getpid()}"
        server = infmouse_app._acquire_single_instance(lambda: shown.append(True), server_name=pipe_name)
        self.assertIsNotNone(server)
        try:
            second = infmouse_app._acquire_single_instance(lambda: None, server_name=pipe_name)
            self.assertIsNone(second)
            self._qt_app.processEvents()
            self.assertEqual(shown, [True])
        finally:
            if server is not None:
                server.close()

    def test_autostart_registry_toggle_and_frozen_first_run(self) -> None:
        subkey = f"Software\\InfMouseTest_{os.getpid()}"
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                settings_path = os.path.join(tmpdir, "infmouse.ini")
                _, win = self._make_window(settings_path, startup_subkey=subkey)
                try:
                    self.assertFalse(win._startup_chk.isChecked())
                    self.assertFalse(win._tray_autostart_action.isChecked())

                    win._startup_chk.click()
                    self.assertTrue(win_input.is_autostart_enabled(subkey=subkey))
                    self.assertTrue(win._tray_autostart_action.isChecked())

                    win._tray_autostart_action.trigger()
                    self.assertFalse(win_input.is_autostart_enabled(subkey=subkey))
                    self.assertFalse(win._startup_chk.isChecked())
                finally:
                    win.quit_app()

                # Frozen (.exe) first run auto-enables startup once.
                frozen_settings = os.path.join(tmpdir, "frozen.ini")
                with mock.patch.object(sys, "frozen", True, create=True):
                    _, frozen_win = self._make_window(frozen_settings, startup_subkey=subkey)
                    try:
                        self.assertTrue(win_input.is_autostart_enabled(subkey=subkey))
                        self.assertTrue(frozen_win._startup_chk.isChecked())
                    finally:
                        frozen_win.quit_app()
        finally:
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, subkey)
            except FileNotFoundError:
                pass

    def test_manual_trigger_ui_and_settings_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            settings_path = os.path.join(tmpdir, "infmouse.ini")
            infmouse_app, win1 = self._make_window(settings_path)
            try:
                self.assertFalse(win1._tracker.manual_mode)
                self.assertTrue(win1._idle_spin.isEnabled())
                win1._move_btn.click()
                self.assertFalse(win1._is_still_mode())

                win1._manual_btn.click()
                self.assertTrue(win1._tracker.manual_mode)
                self.assertTrue(win1._is_still_mode())
                self.assertFalse(win1._move_btn.isEnabled())
                self.assertFalse(win1._radius_spin.isEnabled())
                self.assertFalse(win1._idle_spin.isEnabled())
                self.assertEqual(win1._hero_title.text(), "Manual standby")
                self.assertTrue(win1._tray_manual_action.isChecked())

                # Clicking the orb in Manual mode starts keep-awake immediately.
                with mock.patch.object(infmouse_app, "get_idle_info", return_value=(0, 100)), \
                     mock.patch.object(infmouse_app, "get_cursor_pos", return_value=(400, 400)), \
                     mock.patch.object(infmouse_app, "send_zero_move", return_value=True):
                    win1._hero_btn.click()
                self.assertEqual(win1._tracker.state, MoverState.ACTIVE)
                self.assertEqual(win1._tracker.moves_done, 1)

                # Clicking again stops back to Manual standby.
                win1._hero_btn.click()
                self.assertEqual(win1._tracker.state, MoverState.PAUSED)
                self.assertEqual(win1._hero_title.text(), "Manual standby")
            finally:
                win1.quit_app()

            _, win2 = self._make_window(settings_path)
            try:
                self.assertTrue(win2._tracker.manual_mode)
                self.assertEqual(win2._hero_title.text(), "Manual standby")
            finally:
                win2.quit_app()

    def test_session_lock_stops_and_unlock_resumes(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            settings_path = os.path.join(tmpdir, "infmouse.ini")
            infmouse_app, win = self._make_window(settings_path)
            try:
                # Auto mode: ACTIVE -> stops on lock -> resumes WATCHING on unlock.
                win._tracker.state = MoverState.ACTIVE
                win.on_session_lock_changed(True)
                self.assertTrue(win._session_locked)
                self.assertEqual(win._tracker.state, MoverState.PAUSED)
                self.assertEqual(win._hero_title.text(), "Session locked")
                self.assertFalse(win._awake_flag)

                win.on_session_lock_changed(False)
                self.assertFalse(win._session_locked)
                self.assertEqual(win._tracker.state, MoverState.WATCHING)

                # Paused before lock stays PAUSED on unlock.
                win.toggle_pause()
                self.assertEqual(win._tracker.state, MoverState.PAUSED)
                win.on_session_lock_changed(True)
                win.on_session_lock_changed(False)
                self.assertEqual(win._tracker.state, MoverState.PAUSED)

                # Manual mode ACTIVE -> stops on lock -> immediately restarts ACTIVE on unlock.
                win._manual_btn.click()
                with mock.patch.object(infmouse_app, "get_idle_info", return_value=(0, 100)), \
                     mock.patch.object(infmouse_app, "get_cursor_pos", return_value=(300, 300)), \
                     mock.patch.object(infmouse_app, "send_zero_move", return_value=True):
                    win._hero_btn.click()
                    self.assertEqual(win._tracker.state, MoverState.ACTIVE)
                    self.assertEqual(win._tracker.moves_done, 1)

                    win.on_session_lock_changed(True)
                    self.assertEqual(win._tracker.state, MoverState.PAUSED)
                    win.on_session_lock_changed(False)
                    self.assertEqual(win._tracker.state, MoverState.ACTIVE)
                    self.assertEqual(win._tracker.moves_done, 2)

                # Native Win32 WM_WTSSESSION_CHANGE message through GlobalHotkeyFilter must not crash.
                import ctypes.wintypes as wintypes

                event_filter = infmouse_app.GlobalHotkeyFilter(
                    win.toggle_pause,
                    on_session_change=win.on_session_lock_changed,
                    hwnd=win._hwnd,
                )
                self._qt_app.installNativeEventFilter(event_filter)
                try:
                    win_input.user32.SendMessageW(
                        wintypes.HWND(win._hwnd),
                        win_input.WM_WTSSESSION_CHANGE,
                        win_input.WTS_SESSION_LOCK,
                        0,
                    )
                    self.assertTrue(win._session_locked)
                    win_input.user32.SendMessageW(
                        wintypes.HWND(win._hwnd),
                        win_input.WM_WTSSESSION_CHANGE,
                        win_input.WTS_SESSION_UNLOCK,
                        0,
                    )
                    self.assertFalse(win._session_locked)
                finally:
                    self._qt_app.removeNativeEventFilter(event_filter)
            finally:
                win.quit_app()

    def test_taskbar_and_tray_state_icons(self) -> None:
        from PyQt6.QtCore import QSize

        with tempfile.TemporaryDirectory() as tmpdir:
            settings_path = os.path.join(tmpdir, "infmouse.ini")
            infmouse_app, win = self._make_window(settings_path)
            try:
                icon_watching = infmouse_app.make_tray_icon(MoverState.WATCHING)
                self.assertEqual(
                    [(s.width(), s.height()) for s in icon_watching.availableSizes()],
                    [(16, 16), (20, 20), (24, 24), (32, 32), (48, 48), (64, 64)],
                )
                self.assertNotEqual(
                    infmouse_app.make_taskbar_overlay_image(MoverState.ACTIVE).constBits().asstring(16 * 16 * 4),
                    infmouse_app.make_taskbar_overlay_image(MoverState.WATCHING).constBits().asstring(16 * 16 * 4),
                )
                self.assertGreater(win_input.register_window_message("TaskbarButtonCreated"), 0)

                with mock.patch.object(win._taskbar_overlay, "set_overlay_icon", return_value=True) as overlay_mock:
                    win._tracker.state = MoverState.ACTIVE
                    win._refresh_ui(idle_ms=0)
                    overlay_mock.assert_called_once()
                    _, hicon_active, desc_active = overlay_mock.call_args.args
                    self.assertNotEqual(hicon_active, 0)
                    self.assertIn("active", desc_active.lower())
                    win_input.destroy_icon(hicon_active)

                    self.assertEqual(
                        self._qt_app.windowIcon().pixmap(QSize(32, 32)).cacheKey(),
                        win.windowIcon().pixmap(QSize(32, 32)).cacheKey(),
                    )

                    win.show()
                    self._qt_app.processEvents()
                    self.assertGreaterEqual(overlay_mock.call_count, 2)
                    win_input.destroy_icon(overlay_mock.call_args.args[1])

                    win.on_taskbar_created()
                    self.assertGreaterEqual(overlay_mock.call_count, 3)
                    win_input.destroy_icon(overlay_mock.call_args.args[1])
            finally:
                win.quit_app()

    def test_github_update_parser_fetch_and_popup_flow(self) -> None:
        import hashlib
        import io
        import json

        with tempfile.TemporaryDirectory() as tmpdir:
            settings_path = os.path.join(tmpdir, "infmouse.ini")
            infmouse_app, win = self._make_window(settings_path)
            try:
                self.assertEqual(infmouse_app.parse_version("v2.0"), infmouse_app.parse_version("2.0.0"))
                self.assertGreater(infmouse_app.parse_version("v2.1"), infmouse_app.parse_version("2.0"))
                self.assertEqual(infmouse_app.parse_version("v2.0-beta.1"), (2,))

                exe_bytes = b"MZ" + b"\x90" * 1024
                exe_sha = hashlib.sha256(exe_bytes).hexdigest()
                payload = json.dumps({
                    "tag_name": "v2.3",
                    "draft": False,
                    "prerelease": False,
                    "html_url": "https://github.com/sarashsahu/infmouse-mousemover/releases/tag/v2.3",
                    "body": "# Release Notes\n\n## InfMouse v2.3\n### Highlights\n- **Faster** dial transitions (`app.py`)\n- Fix tray tooltip\n\n---\n\n## InfMouse v2.2\n- Old item skipped",
                    "assets": [
                        {
                            "name": "InfMouse.exe",
                            "size": 100,
                            "browser_download_url": "https://github.com/sarashsahu/infmouse-mousemover/releases/download/v2.3/InfMouse.exe",
                        },
                        {
                            "name": "InfMouseSetup.exe",
                            "size": len(exe_bytes),
                            "digest": f"sha256:{exe_sha}",
                            "browser_download_url": "https://github.com/sarashsahu/infmouse-mousemover/releases/download/v2.3/InfMouseSetup.exe",
                        },
                    ],
                }).encode("utf-8")

                class _FakeResp(io.BytesIO):
                    def __init__(self, data: bytes, final_url: str = "https://objects.githubusercontent.com/test.exe") -> None:
                        super().__init__(data)
                        self._url = final_url
                        self.headers = {"Content-Length": str(len(data))}

                    def geturl(self) -> str:
                        return self._url

                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        return False

                with mock.patch.object(infmouse_app, "urlopen", return_value=_FakeResp(payload)):
                    rel = infmouse_app.fetch_latest_github_release(current_version="2.2")
                self.assertIsNotNone(rel)
                assert rel is not None
                self.assertEqual(rel.version, "2.3")
                self.assertTrue(rel.is_direct_exe)
                self.assertTrue(rel.is_setup_exe)
                self.assertEqual(rel.sha256, exe_sha)
                self.assertIn("• Faster dial transitions", rel.notes)
                self.assertNotIn("Old item skipped", rel.notes)
                self.assertNotIn("#", rel.notes)
                self.assertTrue(rel.download_url.endswith("/InfMouseSetup.exe"))

                # Reject untrusted non-GitHub download hosts.
                bad_payload = json.dumps({
                    "tag_name": "v2.3",
                    "html_url": "https://evil.example.com/InfMouseSetup.exe",
                    "assets": [{"name": "InfMouseSetup.exe", "browser_download_url": "https://evil.example.com/InfMouseSetup.exe"}],
                }).encode("utf-8")
                with mock.patch.object(infmouse_app, "urlopen", return_value=_FakeResp(bad_payload)):
                    self.assertIsNone(infmouse_app.fetch_latest_github_release(current_version="2.2"))

                # Verify installer downloader checks checksum + redirect URL and writes clean file.
                with mock.patch.object(infmouse_app, "urlopen", return_value=_FakeResp(exe_bytes)):
                    downloaded = infmouse_app.download_release_installer(rel, dest_dir=tmpdir)
                self.assertTrue(os.path.isfile(downloaded))
                with open(downloaded, "rb") as fp:
                    self.assertEqual(fp.read(), exe_bytes)

                with mock.patch.object(infmouse_app, "urlopen", return_value=_FakeResp(b"MZ" + b"bad" * 342)):
                    with self.assertRaises(RuntimeError):
                        infmouse_app.download_release_installer(rel, dest_dir=tmpdir)
                self.assertFalse(os.path.exists(downloaded + ".part"))

                # launch_silent_update avoids DETACHED_PROCESS+CREATE_NO_WINDOW conflict and strips _MEI env.
                import subprocess

                with mock.patch.dict(os.environ, {"_MEIPASS2": "C:\\Temp\\_MEI123", "_PYI_ARCHIVE_FILE": "x"}, clear=False), \
                     mock.patch.object(infmouse_app.subprocess, "Popen") as popen_mock:
                    infmouse_app.launch_silent_update(downloaded, "C:\\Apps\\InfMouse\\InfMouse.exe")
                popen_mock.assert_called_once()
                pop_kwargs = popen_mock.call_args.kwargs
                self.assertEqual(pop_kwargs["stdin"], subprocess.DEVNULL)
                self.assertEqual(pop_kwargs["stdout"], subprocess.DEVNULL)
                self.assertEqual(pop_kwargs["stderr"], subprocess.DEVNULL)
                self.assertEqual(pop_kwargs["creationflags"] & subprocess.DETACHED_PROCESS, 0)
                self.assertNotIn("_MEIPASS2", pop_kwargs["env"])
                self.assertNotIn("_PYI_ARCHIVE_FILE", pop_kwargs["env"])

                # In-app Update Now launches silent setup + relaunch cleanly.
                win._on_update_check_ready(rel, False, False)
                self.assertIsNotNone(win._update_dialog)
                assert win._update_dialog is not None
                with mock.patch.object(infmouse_app, "launch_silent_update") as launcher, \
                     mock.patch.object(win, "quit_app") as quit_mock:
                    win._on_download_done(downloaded, "")
                launcher.assert_called_once()
                self.assertEqual(launcher.call_args.args[0], downloaded)
                quit_mock.assert_called_once()
                win._update_dialog.close()

                # Non-setup release opens browser via Download from GitHub; Skip persists version.
                web_rel = infmouse_app.ReleaseInfo("2.4", "https://github.com/sarashsahu/infmouse-mousemover/releases/tag/v2.4", False, is_setup_exe=False)
                win._on_update_check_ready(web_rel, False, False)
                assert win._update_dialog is not None
                dl_btn = next(b for b in win._update_dialog.buttons() if "Download" in b.text())
                with mock.patch("PyQt6.QtGui.QDesktopServices.openUrl") as open_url:
                    dl_btn.click()
                    self._qt_app.processEvents()
                open_url.assert_called_once()
                self.assertEqual(open_url.call_args.args[0].toString(), web_rel.download_url)

                win._on_update_check_ready(rel, False, False)
                assert win._update_dialog is not None
                skip_btn = next(b for b in win._update_dialog.buttons() if "Skip" in b.text())
                skip_btn.click()
                self._qt_app.processEvents()
                self.assertEqual(win._settings.value("skipped_version", "", type=str), "2.3")

                # Skipped version stays suppressed for background checks, but opens on manual check.
                win._on_update_check_ready(rel, False, False)
                self.assertIsNone(win._update_dialog)
                win._on_update_check_ready(rel, True, False)
                self.assertIsNotNone(win._update_dialog)
            finally:
                win.quit_app()


if __name__ == "__main__":
    unittest.main()
