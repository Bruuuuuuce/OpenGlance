from __future__ import annotations

import unittest
from unittest import mock

import numpy as np

from openglance.camera_bridge import CameraFrame, IrCameraBridge
from openglance.config import AppConfig, MODELS_DIR
from openglance.head_pose import AdaptivePoseKalman
from openglance.notifier import (
    DEFAULT_NOTIFICATION_CHANNELS,
    AlertMessage,
    GenericWebhookChannel,
    NotificationChannel,
    register_notification_channel,
)
from openglance.pad_battery import PadBatteryMonitor, PadBatteryStatus, _parse_dumpsys_battery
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
        d["pad_battery"]["low_threshold_percent"] = 1
        loaded = AppConfig.from_dict(d)
        self.assertEqual(loaded.camera.ir_torch_percent, 100)
        self.assertEqual(loaded.camera.head_pose_mode, "auto")
        self.assertEqual(loaded.camera.source_mode, "auto")
        self.assertEqual(loaded.camera.device_id, "0")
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


if __name__ == "__main__":
    unittest.main()
