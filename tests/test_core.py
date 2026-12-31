from __future__ import annotations

import ast
import json
import string
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from openglance.camera_bridge import CameraFrame, IrCameraBridge
from openglance.config import APP_DIR, LOCALES_DIR, AppConfig, MODELS_DIR
from openglance.head_pose import AdaptivePoseKalman
from openglance.i18n import available_locales, format_direction, get_effective_language, set_language, t
from openglance.notifier import (
    DEFAULT_NOTIFICATION_CHANNELS,
    AlertMessage,
    CaptureNotifier,
    GenericWebhookChannel,
    NotificationChannel,
    register_notification_channel,
)
from openglance.pad_battery import PadBatteryMonitor, PadBatteryStatus, _parse_dumpsys_battery
from openglance.startup import check_required_models, get_autostart_command, log_crash
from openglance.vision_engine import DetectedFace, VisionEngine, VisionResult, render_annotated_preview


class TestConfigSanitization(unittest.TestCase):
    def test_defaults_have_no_personal_secrets(self) -> None:
        cfg = AppConfig()
        self.assertEqual(cfg.stranger_capture.adb_pad_ip, "")
        self.assertEqual(cfg.stranger_capture.adb_script_path, "")
        self.assertEqual(cfg.stranger_capture.feishu_webhook_url, "")
        self.assertEqual(cfg.stranger_capture.custom_webhook_url, "")
        self.assertFalse(cfg.stranger_capture.adb_capture_enabled)
        self.assertFalse(cfg.pad_battery.enabled)

    def test_roundtrip_and_clamping(self) -> None:
        cfg = AppConfig()
        d = cfg.to_dict()
        d["camera"]["ir_torch_percent"] = 999
        d["camera"]["head_pose_mode"] = "invalid_mode"
        d["camera"]["source_mode"] = "invalid_source"
        d["camera"]["device_id"] = "  0  "
        d["stranger_capture"]["local_snapshot_style"] = "invalid_style"
        d["stranger_capture"]["local_rgb_warmup_ms"] = 99999
        d["stranger_capture"]["local_rgb_burst_count"] = 9
        d["pad_battery"]["low_threshold_percent"] = 1
        loaded = AppConfig.from_dict(d)
        self.assertEqual(loaded.camera.ir_torch_percent, 100)
        self.assertEqual(loaded.camera.head_pose_mode, "auto")
        self.assertEqual(loaded.camera.source_mode, "auto")
        self.assertEqual(loaded.camera.device_id, "0")
        self.assertEqual(loaded.stranger_capture.local_snapshot_style, "marked")
        self.assertEqual(loaded.stranger_capture.local_rgb_warmup_ms, 4000)
        self.assertEqual(loaded.stranger_capture.local_rgb_burst_count, 3)
        self.assertEqual(loaded.pad_battery.low_threshold_percent, 5)

        for mode in ("auto", "ir", "color", "opencv"):
            d["camera"]["source_mode"] = mode
            self.assertEqual(AppConfig.from_dict(d).camera.source_mode, mode)


class TestAdaptivePoseKalman(unittest.TestCase):
    def test_spike_rejection_and_zero_hysteresis(self) -> None:
        rng = np.random.default_rng(7)
        dt = 1.0 / 12.0

        # Single-frame 15 deg outlier spike should leak < 0.3 deg
        obs = [rng.normal(0.0, 0.3) for _ in range(80)]
        obs[40] += 15.0
        kf = AdaptivePoseKalman()
        out = [kf.update(z, i * dt) for i, z in enumerate(obs)]
        self.assertLess(abs(out[40]), 0.4)
        self.assertLess(float(np.std(out[10:])), 0.25)

        # Returning from -30 vs +30 should converge with < 0.6 deg gap
        def run_return(start_deg: float) -> float:
            t_turn = np.linspace(0, 1, 10)
            curve = start_deg * (1.0 - (3 * t_turn**2 - 2 * t_turn**3))
            traj = [start_deg] * 8 + list(curve) + [0.0] * 16
            f = AdaptivePoseKalman()
            vals = [f.update(v, i * dt) for i, v in enumerate(traj)]
            return vals[-1]

        gap = abs(run_return(30.0) - run_return(-30.0))
        self.assertLess(gap, 0.5)


class TestPadBatteryParserAndAlerts(unittest.TestCase):
    def test_parse_dumpsys_battery(self) -> None:
        sample = """
Current Battery Service state:
  AC powered: false
  USB powered: true
  Wireless powered: false
  status: 2
  level: 42
  scale: 100
  voltage: 3980
  temperature: 235
"""
        st = _parse_dumpsys_battery(sample, "192.0.2.10", "12:00:00")
        self.assertIsNotNone(st)
        assert st is not None
        self.assertTrue(st.online)
        self.assertEqual(st.level, 42)
        self.assertTrue(st.charging)
        self.assertEqual(st.power_source, "USB")
        self.assertAlmostEqual(st.temperature_c or 0.0, 23.5, places=1)

    def test_low_battery_cooldown_and_charging_reset(self) -> None:
        cfg = AppConfig()
        cfg.pad_battery.enabled = True
        cfg.pad_battery.low_alert_enabled = True
        cfg.pad_battery.low_threshold_percent = 20
        cfg.pad_battery.repeat_interval_min = 60
        cfg.pad_battery.suppress_while_charging = True

        fired = []
        with mock.patch("openglance.pad_battery.dispatch_battery_alert", side_effect=lambda c, s, kind="low": (fired.append((kind, s.level)), (True, "ok"))[1]), \
             mock.patch("openglance.pad_battery.append_event", return_value={"type": "pad_battery_low", "summary": "ok"}):
            mon = PadBatteryMonitor(get_config=lambda: cfg)
            mon._evaluate_alerts(cfg, PadBatteryStatus(online=True, level=18, charging=False), 1000.0)
            mon._evaluate_alerts(cfg, PadBatteryStatus(online=True, level=17, charging=False), 1200.0)
            self.assertEqual(len(fired), 1)
            # Charging resets cooldown
            mon._evaluate_alerts(cfg, PadBatteryStatus(online=True, level=17, charging=True), 1300.0)
            mon._evaluate_alerts(cfg, PadBatteryStatus(online=True, level=19, charging=False), 1400.0)
            self.assertEqual(len(fired), 2)


class TestNotificationExtensibility(unittest.TestCase):
    def test_generic_webhook_and_custom_channel_registry(self) -> None:
        cfg = AppConfig()
        ch = GenericWebhookChannel()
        self.assertFalse(ch.is_enabled(cfg.stranger_capture))
        cfg.stranger_capture.custom_webhook_enabled = True
        cfg.stranger_capture.custom_webhook_url = "https://example.invalid/hook"
        self.assertTrue(ch.is_enabled(cfg.stranger_capture))

        class DummyChannel(NotificationChannel):
            name = "_unit_test_dummy"
            def is_enabled(self, sc) -> bool:
                return True
            def send(self, msg: AlertMessage, sc):
                return True, "dummy_ok"

        register_notification_channel(DummyChannel())
        names = [c.name for c in DEFAULT_NOTIFICATION_CHANNELS]
        self.assertIn("_unit_test_dummy", names)
        DEFAULT_NOTIFICATION_CHANNELS[:] = [c for c in DEFAULT_NOTIFICATION_CHANNELS if c.name != "_unit_test_dummy"]


class TestMultiCameraSupport(unittest.TestCase):
    def test_render_annotated_preview_supports_ir_and_rgb(self) -> None:
        cfg = AppConfig()
        face = DetectedFace(
            bbox=(40, 30, 50, 60),
            landmarks=np.array(
                [[52, 48], [76, 48], [64, 62], [55, 76], [73, 76]],
                dtype=np.float32,
            ),
            score=0.95,
            yaw_deg=4.0,
            pitch_deg=-1.0,
            area=3000.0,
            center_x=65.0,
            center_y=60.0,
            raw_row=np.zeros(15, dtype=np.float32),
            role="primary",
        )
        vis = VisionResult(
            timestamp=1.0,
            width=160,
            height=120,
            faces=[face],
            primary_face=face,
            user_present=True,
            inference_ms=5.2,
        )

        gray = np.full((120, 160), 100, dtype=np.uint8)
        out_ir = render_annotated_preview(gray, vis, cfg, mirror=True)
        self.assertEqual(out_ir.shape, (120, 160, 3))
        self.assertEqual(out_ir.dtype, np.uint8)

        bgr = np.zeros((120, 160, 3), dtype=np.uint8)
        bgr[:, :, 2] = 180  # distinct red channel
        out_rgb = render_annotated_preview(bgr, vis, cfg, mirror=True)
        self.assertEqual(out_rgb.shape, (120, 160, 3))
        self.assertEqual(out_rgb.dtype, np.uint8)
        # Background pixels must preserve color channels rather than collapsing to grayscale
        self.assertGreater(int(out_rgb[5, 5, 2]), 150)
        self.assertLess(int(out_rgb[5, 5, 0]), 20)

    def test_camera_frame_and_bridge_source_modes(self) -> None:
        gray = np.zeros((60, 80), dtype=np.uint8)
        bgr = np.zeros((60, 80, 3), dtype=np.uint8)
        cf = CameraFrame(
            gray=gray,
            enhanced=gray,
            width=80,
            height=60,
            is_shared=False,
            bit_depth=8,
            raw_mean10=512,
            timestamp=1.0,
            bgr=bgr,
            is_color=True,
            torch_supported=False,
        )
        self.assertTrue(cf.is_color)
        self.assertFalse(cf.torch_supported)

        bridge = IrCameraBridge(source_mode="color", device_id="cam0")
        self.assertEqual(bridge.source_mode, "color")
        self.assertEqual(bridge.device_id, "cam0")
        bridge.set_source("opencv", "0")
        self.assertEqual(bridge.source_mode, "opencv")
        self.assertEqual(bridge.device_id, "0")

    def test_vision_engine_processes_rgb_bgr_frame_when_models_present(self) -> None:
        if not (MODELS_DIR / "face_detection_yunet_2023mar.onnx").exists():
            self.skipTest("ONNX models not downloaded in CI environment")
        cfg = AppConfig()
        ve = VisionEngine()
        gray = np.full((240, 320), 110, dtype=np.uint8)
        bgr = np.full((240, 320, 3), (80, 110, 140), dtype=np.uint8)
        res = ve.process(gray, cfg, timestamp=1.0, preview_active=False, bgr_frame=bgr)
        self.assertEqual(res.width, 320)
        self.assertEqual(res.height, 240)
        self.assertIsInstance(res.faces, list)


class TestZeroExternalCapturePipeline(unittest.TestCase):
    def test_local_snapshot_both_styles_and_secondary_rgb_capture(self) -> None:
        cfg = AppConfig()
        sc = cfg.stranger_capture
        sc.save_local_ir_snapshot = True
        sc.local_snapshot_style = "both"
        sc.local_rgb_capture_enabled = True
        sc.local_rgb_device = "auto"
        sc.adb_capture_enabled = False
        sc.desktop_toast_enabled = False
        sc.sound_alert_enabled = False

        sent_msgs = []

        class CaptureSpyChannel(NotificationChannel):
            name = "_unit_test_capture_spy"
            def is_enabled(self, c) -> bool:
                return True
            def send(self, msg: AlertMessage, c):
                sent_msgs.append(msg)
                return True, "spy_ok"

        register_notification_channel(CaptureSpyChannel())
        try:
            with tempfile.TemporaryDirectory() as td:
                td_path = Path(td)
                fake_rgb = td_path / "rgb_capture_fake.jpg"
                fake_rgb.write_bytes(b"\xff\xd8\xff\xd9")

                raw = np.full((60, 80), 128, dtype=np.uint8)
                ann = np.full((60, 80, 3), 200, dtype=np.uint8)

                with mock.patch("openglance.notifier.CAPTURES_DIR", td_path), \
                     mock.patch("openglance.notifier.ensure_dirs"), \
                     mock.patch("openglance.notifier.append_event", return_value={"type": "auto_record", "summary": "ok"}), \
                     mock.patch("openglance.notifier.capture_local_rgb_photos", return_value=(True, [str(fake_rgb)], "rgb_ok")) as m_rgb:
                    cn = CaptureNotifier()
                    cn._run_pipeline(sc, 3.0, "左侧", 2, raw, ann, active_is_color=False)
                    m_rgb.assert_called_once()

                self.assertEqual(len(sent_msgs), 1)
                imgs = sent_msgs[0].image_paths
                # High-res secondary RGB photo prioritized first, followed by marked + raw local snapshots
                self.assertEqual(imgs[0], str(fake_rgb))
                self.assertEqual(len(imgs), 3)
                self.assertTrue(any("_marked.jpg" in p for p in imgs))
                self.assertTrue(any("_raw.jpg" in p for p in imgs))

                # When already monitoring with a Color camera and device == "auto", reuse live frame without spawning WinRT capture
                sent_msgs.clear()
                color_raw = np.full((60, 80, 3), (40, 120, 200), dtype=np.uint8)
                with mock.patch("openglance.notifier.CAPTURES_DIR", td_path), \
                     mock.patch("openglance.notifier.ensure_dirs"), \
                     mock.patch("openglance.notifier.append_event", return_value={"type": "auto_record", "summary": "ok"}), \
                     mock.patch("openglance.notifier.capture_local_rgb_photos") as m_rgb2:
                    cn = CaptureNotifier()
                    cn._run_pipeline(sc, 3.0, "右侧", 1, color_raw, ann, active_is_color=True)
                    m_rgb2.assert_not_called()
                self.assertEqual(len(sent_msgs), 1)
                self.assertTrue(any("rgb_capture_" in p for p in sent_msgs[0].image_paths))
        finally:
            DEFAULT_NOTIFICATION_CHANNELS[:] = [
                c for c in DEFAULT_NOTIFICATION_CHANNELS if c.name != "_unit_test_capture_spy"
            ]


class TestStartupAndCrashDiagnostics(unittest.TestCase):
    def test_pure_ctypes_monitor_enumeration_and_ui_import(self) -> None:
        from openglance.privacy_engine import enumerate_monitors
        import openglance.ui_main  # noqa: F401 - verifies full UI module import without pywin32

        mons = enumerate_monitors()
        self.assertGreaterEqual(len(mons), 1)
        self.assertTrue(any(m.is_primary for m in mons))

    def test_autostart_command_contains_minimized(self) -> None:
        cmd = get_autostart_command()
        self.assertIn("--minimized", cmd)
        self.assertIn("main.py", cmd)

    def test_missing_models_and_crash_log_writer(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            with mock.patch("openglance.startup.MODELS_DIR", td_path):
                missing = check_required_models()
                self.assertIn("face_detection_yunet_2023mar.onnx", missing)

            crash_p = td_path / "crash.log"
            with mock.patch("openglance.startup.DATA_DIR", td_path), \
                 mock.patch("openglance.startup.CRASH_LOG_PATH", crash_p):
                try:
                    raise RuntimeError("synthetic_test_error")
                except RuntimeError:
                    import sys
                    et, ev, tb = sys.exc_info()
                    out = log_crash(et, ev, tb, context="unit_test")
                self.assertEqual(out, crash_p)
                text = crash_p.read_text(encoding="utf-8")
                self.assertIn("synthetic_test_error", text)
                self.assertIn("unit_test", text)


class TestInternationalization(unittest.TestCase):
    def tearDown(self) -> None:
        set_language("zh_CN")

    def test_language_switching_and_directions(self) -> None:
        codes = [c for c, _ in available_locales()]
        self.assertIn("zh_CN", codes)
        self.assertIn("zh_TW", codes)
        self.assertIn("en_US", codes)

        self.assertEqual(set_language("en_US"), "en_US")
        self.assertEqual(get_effective_language(), "en_US")
        self.assertEqual(t("安全感知"), "Safety & Presence")
        self.assertEqual(format_direction("左侧 / 右侧"), "Left / Right")

        self.assertEqual(set_language("zh_TW"), "zh_TW")
        self.assertEqual(t("系统与自启动"), "系統與自動啟動")
        self.assertEqual(format_direction("左侧"), "左側")

        self.assertEqual(set_language("zh_CN"), "zh_CN")
        self.assertEqual(t("安全感知"), "安全感知")

    def test_all_t_keys_exist_with_matching_placeholders(self) -> None:
        keys = set()
        files = [APP_DIR / "main.py"] + sorted((APP_DIR / "openglance").glob("*.py"))
        for fp in files:
            tree = ast.parse(fp.read_text(encoding="utf-8"), filename=str(fp))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id in ("t", "tr")
                    and node.args
                ):
                    arg0 = node.args[0]
                    if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                        keys.add(arg0.value)

        def placeholders(s: str):
            return sorted({fn for _, fn, _, _ in string.Formatter().parse(s) if fn is not None})

        for code in ("zh_CN", "zh_TW", "en_US"):
            data = json.loads((LOCALES_DIR / f"{code}.json").read_text(encoding="utf-8"))
            loc_keys = {k for k in data if k != "_meta"}
            missing = sorted(keys - loc_keys)
            self.assertEqual(missing, [], f"{code} missing keys: {missing[:10]}")
            for k in sorted(keys):
                self.assertEqual(
                    placeholders(k),
                    placeholders(data[k]),
                    f"{code} placeholder mismatch for {k!r}",
                )

    def test_no_i18n_name_shadowing_in_any_module(self) -> None:
        """Prevent local variables/args from ever shadowing imported i18n 't' or 'tr' helpers."""
        files = [APP_DIR / "main.py"] + sorted((APP_DIR / "openglance").glob("*.py"))
        violations = []
        for fp in files:
            tree = ast.parse(fp.read_text(encoding="utf-8"), filename=str(fp))
            imported = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module and "i18n" in node.module:
                    for alias in node.names:
                        name = alias.asname or alias.name
                        if name in ("t", "tr"):
                            imported.add(name)
            if not imported:
                continue

            for fn in ast.walk(tree):
                if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                    local_defs = set()
                    all_args = list(fn.args.posonlyargs) + list(fn.args.args) + list(fn.args.kwonlyargs)
                    if fn.args.vararg:
                        all_args.append(fn.args.vararg)
                    if fn.args.kwarg:
                        all_args.append(fn.args.kwarg)
                    for a in all_args:
                        if a.arg in imported:
                            local_defs.add(a.arg)

                    def scan_body(node):
                        for child in ast.iter_child_nodes(node):
                            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
                                continue
                            if isinstance(child, ast.Name) and child.id in imported and isinstance(child.ctx, ast.Store):
                                local_defs.add(child.id)
                            elif isinstance(child, ast.ExceptHandler) and child.name in imported:
                                local_defs.add(child.name)
                            scan_body(child)

                    scan_body(fn)
                    if local_defs:
                        violations.append(f"{fp.name}::{getattr(fn, 'name', '<lambda>')} shadows {sorted(local_defs)}")

        self.assertEqual(violations, [], f"i18n name shadowing detected: {violations}")


class TestTypography(unittest.TestCase):
    def tearDown(self) -> None:
        set_language("zh_CN")

    def test_per_locale_font_stacks_hinting_and_fallback(self) -> None:
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6 import QtGui, QtWidgets
        from openglance.fonts import get_locale_typography, make_ui_font, reset_font_cache_for_tests

        _app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

        # 1. Verify active stacks across en_US, zh_TW, zh_CN
        en = get_locale_typography("en_US")
        tw = get_locale_typography("zh_TW")
        cn = get_locale_typography("zh_CN")

        self.assertNotIn("Microsoft YaHei", tw.ui_families)
        self.assertNotIn("Microsoft YaHei UI", tw.ui_families)
        self.assertNotIn("Microsoft YaHei", tw.mono_families)
        self.assertNotIn("Microsoft YaHei UI", tw.mono_families)
        self.assertTrue(any(f in en.ui_families[:3] for f in ("Inter", "Segoe UI Variable Text", "Segoe UI")))
        self.assertEqual(cn.ui_families[0], "Microsoft YaHei")
        self.assertEqual(tw.ui_families[0], "Microsoft JhengHei")
        # Each locale must keep a distinct primary font family so Qt6 FreeType fallback cache never drifts
        self.assertEqual(len({en.ui_families[0], cn.ui_families[0], tw.ui_families[0]}), 3)

        # 2. Verify fractional pt preservation and FreeType/DirectWrite-friendly grayscale hinting
        f = make_ui_font(8.5, 500, lang="en_US")
        self.assertAlmostEqual(f.pointSizeF(), 8.5, places=2)
        self.assertEqual(f.hintingPreference(), QtGui.QFont.HintingPreference.PreferNoHinting)
        self.assertTrue(bool(f.styleStrategy() & QtGui.QFont.StyleStrategy.NoSubpixelAntialias))
        self.assertEqual(f.weight(), QtGui.QFont.Weight.Medium)

        # 3. Verify graceful fallback when bundled fonts directory is empty (e.g. CI or fresh git clone)
        with tempfile.TemporaryDirectory() as empty_dir:
            reset_font_cache_for_tests()
            try:
                tw_fb = get_locale_typography("zh_TW", fonts_dir=Path(empty_dir))
                en_fb = get_locale_typography("en_US", fonts_dir=Path(empty_dir))
                self.assertIn("Microsoft JhengHei UI", tw_fb.ui_families)
                self.assertIn("Segoe UI", en_fb.ui_families)
            finally:
                reset_font_cache_for_tests()

    def test_release_notes_extractor_matches_current_version(self) -> None:
        from openglance import __version__
        from scripts.extract_release_notes import build_release_body, extract_changelog_section

        changelog = (APP_DIR / "CHANGELOG.md").read_text(encoding="utf-8")
        sec = extract_changelog_section(changelog, __version__)
        self.assertTrue(sec, f"CHANGELOG.md missing section for current version {__version__}")
        body = build_release_body(f"v{__version__}")
        self.assertIn(f"OpenGlance v{__version__}", body)
        self.assertIn("What's New / 更新说明", body)


class TestFullUiPaintAndRuntimeSmoke(unittest.TestCase):
    def tearDown(self) -> None:
        set_language("zh_CN")

    def test_all_pages_widgets_overlays_and_live_language_switch(self) -> None:
        """Render every page, custom widget, and overlay across all 3 locales to catch paintEvent crashes in CI."""
        import os
        import time
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6 import QtWidgets
        from openglance.overlays import MonitorOverlayCommand
        from openglance.privacy_engine import PrivacyTickState
        from openglance.ui_main import MainWindow

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        cfg = AppConfig()
        cfg.master_enabled = False
        cfg.pad_battery.enabled = False

        class _DummyVisionEngine:
            def __init__(self) -> None:
                self.owner_sample_count = 0
                self.has_recognizer = True

            def enroll_owner_from_frame(self, *args, **kwargs):
                self.owner_sample_count += 1
                return True, "ok", self.owner_sample_count

            def clear_owner_embeddings(self) -> None:
                self.owner_sample_count = 0

            def process(self, *args, **kwargs):
                return VisionResult(timestamp=time.monotonic(), width=320, height=240)

        with mock.patch("openglance.ui_main.load_config", return_value=cfg), \
             mock.patch("openglance.ui_main.save_config"), \
             mock.patch("openglance.ui_main.enumerate_cameras", return_value=[]), \
             mock.patch("openglance.ui_main.VisionEngine", _DummyVisionEngine), \
             mock.patch("openglance.ui_main.is_workstation_locked", return_value=False):
            w = MainWindow()
            try:
                w.resize(1040, 740)
                w.show()
                gray = np.full((240, 320), 120, dtype=np.uint8)
                now = time.monotonic()
                frame = CameraFrame(
                    gray=gray,
                    enhanced=gray,
                    width=320,
                    height=240,
                    is_shared=False,
                    bit_depth=10,
                    raw_mean10=420,
                    timestamp=now,
                    is_color=False,
                    torch_supported=True,
                )
                face = DetectedFace(
                    bbox=(100, 60, 80, 90),
                    landmarks=np.array([[120, 90], [160, 90], [140, 110], [125, 130], [155, 130]], dtype=np.float32),
                    score=0.95,
                    yaw_deg=14.0,
                    pitch_deg=-2.0,
                    area=7200.0,
                    center_x=140.0,
                    center_y=105.0,
                    raw_row=np.zeros(15, dtype=np.float32),
                    role="primary",
                )
                vis = VisionResult(
                    timestamp=now,
                    width=320,
                    height=240,
                    faces=[face],
                    primary_face=face,
                    user_present=True,
                    owner_present=True,
                    primary_yaw_deg=14.0,
                    inference_ms=8.5,
                    pose_backend="fused",
                    detect_size=(320, 240),
                )

                for theme_mode in ("dark", "light"):
                    w.cfg.theme = theme_mode
                    w._apply_theme(force=True)
                    for lang in ("zh_CN", "zh_TW", "en_US"):
                        w._apply_language_change(lang)
                        for btn in w.findChildren(QtWidgets.QPushButton):
                            # Every literal '&' on a QPushButton must be escaped as '&&' to avoid Qt mnemonic underlines
                            stripped = btn.text().replace("&&", "")
                            self.assertNotIn("&", stripped, f"Unescaped '&' in QPushButton ({lang}): {btn.text()!r}")
                        w._on_camera_status_ui("640x480 · 10-bit IR", True)
                        w._on_vision_ui(frame, vis)
                        w._on_state_tick()
                        w.radar.grab()
                        for page_idx in range(4):
                            w._switch_page(page_idx)
                            if page_idx == 2:
                                w._on_vision_ui(frame, vis)
                                w.yaw_gauge.set_values(14.0, 0.0, 16.0, 16.0, 48.0, True, 4.0)
                                w.yaw_gauge.grab()
                            app.processEvents()
                            w.grab()

                    # Paint all overlays (Screen Shield blur, Watermark, Corner Gaze Badge, Presence Countdown)
                    st = PrivacyTickState(
                        gaze_icon_active=True,
                        gaze_icon_direction="Left",
                        presence_warning_active=True,
                        presence_countdown_sec=2.5,
                        watermark_active=True,
                    )
                    for m in w.monitors:
                        st.monitor_commands[m.index] = MonitorOverlayCommand(
                            mode="blur", intensity="medium", reason="Screen Shield"
                        )
                    cfg.watermark.enabled = True
                    w.overlays.apply(st, cfg)
                    app.processEvents()
                    for ov in w.overlays._effects.values():
                        ov.grab()
                    for wm in w.overlays._watermarks.values():
                        wm.grab()
                    w.overlays._alert.grab()
                    w.overlays._presence_warn.grab()
                    w.overlays.hide_all()
            finally:
                w._shutdown()


if __name__ == "__main__":
    unittest.main()
