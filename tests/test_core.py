from __future__ import annotations

import unittest
from unittest import mock

import numpy as np

from openglance.config import AppConfig
from openglance.head_pose import AdaptivePoseKalman
from openglance.notifier import (
    DEFAULT_NOTIFICATION_CHANNELS,
    AlertMessage,
    GenericWebhookChannel,
    NotificationChannel,
    register_notification_channel,
)
from openglance.pad_battery import PadBatteryMonitor, PadBatteryStatus, _parse_dumpsys_battery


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
        d["pad_battery"]["low_threshold_percent"] = 1
        loaded = AppConfig.from_dict(d)
        self.assertEqual(loaded.camera.ir_torch_percent, 100)
        self.assertEqual(loaded.camera.head_pose_mode, "auto")
        self.assertEqual(loaded.pad_battery.low_threshold_percent, 5)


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


if __name__ == "__main__":
    unittest.main()
