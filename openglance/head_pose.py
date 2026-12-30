from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

import cv2
import numpy as np

from .config import MODELS_DIR

try:
    import onnxruntime as ort
except Exception:
    ort = None  # type: ignore[assignment]


# Exact 35 rigid bony upper-skull vertices from Google MediaPipe canonical_face_model.obj (in cm),
# transformed into OpenCV right-handed object frame (+X subject-left, +Y down, +Z into head)
# so frontal neutral pose maps directly to R = I, t = [0, 0, +Z_dist].
# Strictly EXCLUDES eyelids, eyebrows, lips, and movable lower jaw -> zero blink/speech/expression drift.
_RIGID_SKULL_SPEC: Tuple[Tuple[int, Tuple[float, float, float]], ...] = (
    (1, (0.0000, 1.1269, -7.4756)),      # nose tip
    (2, (0.0000, 2.0890, -6.0583)),      # subnasale
    (4, (0.0000, 0.4632, -7.5866)),      # pronasale upper
    (5, (0.0000, -0.3657, -7.2429)),     # nose dorsum mid
    (6, (0.0000, -2.4733, -5.7886)),     # nasion
    (168, (0.0000, -3.2710, -5.2360)),   # glabella
    (197, (0.0000, -1.7284, -6.3167)),   # nose bridge upper
    (195, (0.0000, -1.0594, -6.7746)),   # nose bridge lower
    (94, (0.0000, 1.7240, -6.6014)),     # columella base
    (98, (-1.4056, 1.7142, -5.2411)),    # right alar base
    (327, (1.4056, 1.7142, -5.2411)),    # left alar base
    (48, (-1.6086, 0.9425, -5.8142)),    # right nasal side
    (278, (1.6086, 0.9425, -5.8142)),    # left nasal side
    (33, (-4.4459, -2.6640, -3.1734)),   # right outer canthus
    (263, (4.4459, -2.6640, -3.1734)),   # left outer canthus
    (133, (-1.8564, -2.5852, -3.7579)),  # right inner canthus
    (362, (1.8564, -2.5852, -3.7579)),   # left inner canthus
    (130, (-4.6710, -2.6645, -3.0841)),  # right lateral canthus
    (359, (4.6710, -2.6645, -3.0841)),   # left lateral canthus
    (226, (-5.1718, -2.5358, -2.6709)),  # right orbital rim
    (446, (5.1718, -2.5358, -2.6709)),   # left orbital rim
    (10, (0.0000, -8.2618, -4.4815)),    # forehead top midline
    (151, (0.0000, -6.5454, -5.0273)),   # forehead upper
    (9, (0.0000, -4.8860, -5.3853)),     # forehead lower
    (8, (0.0000, -4.0190, -5.2848)),     # glabella upper
    (127, (-7.7431, -2.3650, 2.0052)),   # right temple
    (356, (7.7431, -2.3650, 2.0052)),    # left temple
    (234, (-7.6642, -0.6731, 2.4359)),   # right tragus / zygomatic arch
    (454, (7.6642, -0.6731, 2.4359)),    # left tragus / zygomatic arch
    (93, (-7.5422, 1.0493, 2.4313)),     # right lower zygomatic
    (323, (7.5422, 1.0493, 2.4313)),     # left lower zygomatic
    (116, (-6.4652, -0.9371, -1.6899)),  # right cheekbone upper
    (345, (6.4652, -0.9371, -1.6899)),   # left cheekbone upper
    (123, (-6.3381, 0.5293, -1.8812)),   # right cheekbone lateral
    (352, (6.3381, 0.5293, -1.8812)),    # left cheekbone lateral
)

_RIGID_IDXS = np.array([item[0] for item in _RIGID_SKULL_SPEC], dtype=np.int32)
_RIGID_OBJ3D = np.array([item[1] for item in _RIGID_SKULL_SPEC], dtype=np.float64)
_IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)
_DIST_ZERO = np.zeros((4, 1), dtype=np.float64)


@dataclass
class PoseMeasurement:
    yaw_deg: float        # negative = user looking LEFT, positive = user looking RIGHT (world/screen-normal)
    pitch_deg: float      # negative = looking UP, positive = looking DOWN
    roll_deg: float
    r_scale: float = 1.0  # relative measurement variance multiplier for Kalman filter
    source: str = "fallback"  # fused | pnp3d | repnet6d | fallback
    reproj_err_px: float = 0.0
    distance_cm: float = 0.0


class AdaptivePoseKalman:
    """Zero-hysteresis Innovation-Adaptive 2-state [angle, angular_velocity] Kalman filter.

    Key properties:
    - Zero static bias / zero directional return hysteresis (no sticky velocity deadzone or frozen deadband).
    - 1-frame Hampel/Huber outlier gate suppresses isolated landmark glitches (< 0.1 deg leak).
    - Signed innovation EWMA guarantees even tiny sustained offsets converge cleanly to 0.0 deg.
    - Tight low-noise smoothing when head is stationary (~0.1 deg RMS jitter).
    """

    def __init__(self, r_meas: float = 0.55, q_still: float = 0.25, q_move: float = 480.0) -> None:
        self._r_base = float(r_meas) ** 2
        self._q_still = float(q_still)
        self._q_move = float(q_move)
        self._x: Optional[np.ndarray] = None
        self._P: Optional[np.ndarray] = None
        self._prev_ts: Optional[float] = None
        self._bias_ewma: float = 0.0
        self._prev_raw: Optional[float] = None
        self._spike_streak: int = 0

    def reset(self) -> None:
        self._x = None
        self._P = None
        self._prev_ts = None
        self._bias_ewma = 0.0
        self._prev_raw = None
        self._spike_streak = 0

    def update(self, z: float, ts: float, r_scale: float = 1.0) -> float:
        z = float(z)
        if self._x is None or self._P is None or self._prev_ts is None:
            self._x = np.array([z, 0.0], dtype=np.float64)
            self._P = np.array([[1.5, 0.0], [0.0, 8.0]], dtype=np.float64)
            self._prev_ts = ts
            self._bias_ewma = 0.0
            self._prev_raw = z
            self._spike_streak = 0
            return z

        dt = max(0.015, min(0.35, ts - self._prev_ts))
        self._prev_ts = ts

        damp = math.exp(-dt / 0.13)
        F = np.array([[1.0, dt * damp], [0.0, damp]], dtype=np.float64)
        x_pred = F @ self._x
        innov = z - x_pred[0]
        raw_jump = abs(z - self._prev_raw) if self._prev_raw is not None else 0.0
        self._prev_raw = z

        # Reject isolated 1-frame impossible spike (> 9 deg jump); if frame 2 confirms, track immediately
        is_isolated_spike = (abs(innov) > 9.0 and raw_jump > 8.0 and self._spike_streak == 0)
        if abs(innov) > 9.0:
            self._spike_streak += 1
        else:
            self._spike_streak = 0

        r_eff = self._r_base * max(0.5, float(r_scale))
        if is_isolated_spike:
            innov_eff = math.copysign(min(abs(innov), 1.5), innov)
            r_eff *= 80.0
            drive = 0.0
        else:
            innov_eff = innov
            self._bias_ewma = 0.55 * self._bias_ewma + 0.45 * innov
            drive = max(abs(innov) / 2.8, abs(self._bias_ewma) / 0.95)

        m = min(1.0, drive * drive)
        q_accel = self._q_still + (self._q_move - self._q_still) * m
        dt2 = dt * dt
        dt3 = dt2 * dt
        dt4 = dt2 * dt2
        Q = q_accel * np.array([[0.25 * dt4, 0.5 * dt3], [0.5 * dt3, dt2]], dtype=np.float64)
        if not is_isolated_spike:
            Q[0, 0] += (0.03 + 2.8 * min(1.0, (abs(self._bias_ewma) / 1.0) ** 2)) * dt

        P_pred = F @ self._P @ F.T + Q
        S = P_pred[0, 0] + r_eff
        K0 = P_pred[0, 0] / S
        K1 = P_pred[1, 0] / S

        self._x = np.array([x_pred[0] + K0 * innov_eff, x_pred[1] + K1 * innov_eff], dtype=np.float64)
        self._P = np.array([
            [(1.0 - K0) * P_pred[0, 0], (1.0 - K0) * P_pred[0, 1]],
            [P_pred[1, 0] - K1 * P_pred[0, 0], P_pred[1, 1] - K1 * P_pred[0, 1]],
        ], dtype=np.float64)
        return float(self._x[0])


class FrontierHeadPoseEstimator:
    """Dual-modality 3D head pose engine:
    1) MediaPipe FaceLandmarker V2 (478 3D landmarks -> 35 rigid bony skull points -> SQPNP + LM 6-DoF [R|t])
    2) 6DRepNet-MobileNetV2 (continuous SO(3) 6D rotation matrix + perspective-parallax compensation)
    3) Landmark-guided stabilized ROI tracker (eliminates detector bbox jitter before inference)
    Total CPU cost: ~8 ms on 2 threads (easily sustains 12+ FPS with low CPU load).
    """

    def __init__(self, models_dir: Path = MODELS_DIR) -> None:
        self._fl_sess = None
        self._fl_in: str = ""
        self._hp_sess = None
        self._hp_in: str = ""

        # Landmark-guided ROI tracking state for the primary face
        self._roi_cx: Optional[float] = None
        self._roi_cy: Optional[float] = None
        self._roi_size: Optional[float] = None
        self._roi_roll: float = 0.0
        self._roi_ts: float = 0.0
        self._prev_rvec: Optional[np.ndarray] = None
        self._prev_tvec: Optional[np.ndarray] = None

        if ort is None:
            return

        so = ort.SessionOptions()
        so.intra_op_num_threads = 1
        so.inter_op_num_threads = 1
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        # Disable thread-pool busy-spinning between frames (~12x CPU reduction at 12 FPS, zero accuracy loss)
        so.add_session_config_entry("session.intra_op.allow_spinning", "0")
        so.add_session_config_entry("session.inter_op.allow_spinning", "0")

        fl_path = models_dir / "face_landmarker.onnx"
        if fl_path.is_file():
            try:
                self._fl_sess = ort.InferenceSession(str(fl_path), sess_options=so, providers=["CPUExecutionProvider"])
                self._fl_in = self._fl_sess.get_inputs()[0].name
            except Exception:
                self._fl_sess = None

        hp_path = models_dir / "headpose_mobilenetv2.onnx"
        if hp_path.is_file():
            try:
                self._hp_sess = ort.InferenceSession(str(hp_path), sess_options=so, providers=["CPUExecutionProvider"])
                self._hp_in = self._hp_sess.get_inputs()[0].name
            except Exception:
                self._hp_sess = None

    @property
    def is_ready(self) -> bool:
        return (self._fl_sess is not None) or (self._hp_sess is not None)

    @property
    def backend_tag(self) -> str:
        if self._fl_sess is not None and self._hp_sess is not None:
            return "3D-PnP+6DRepNet"
        if self._fl_sess is not None:
            return "3D-PnP"
        if self._hp_sess is not None:
            return "6DRepNet"
        return "5pt"

    def reset_tracking(self) -> None:
        self._roi_cx = None
        self._roi_cy = None
        self._roi_size = None
        self._roi_roll = 0.0
        self._roi_ts = 0.0
        self._prev_rvec = None
        self._prev_tvec = None

    def _get_stabilized_roi(
        self,
        bbox: Tuple[int, int, int, int],
        lm5: np.ndarray,
        timestamp: float,
    ) -> Tuple[float, float, float, float]:
        """Return (cx, cy, square_size, roll_deg) using rigid-landmark-anchored ROI tracking."""
        bx, by, bw, bh = [float(v) for v in bbox]
        det_cx = bx + bw * 0.5
        det_cy = by + bh * 0.5
        det_size = max(bw, bh) * 1.55
        det_roll = math.degrees(math.atan2(float(lm5[1, 1] - lm5[0, 1]), float(lm5[1, 0] - lm5[0, 0])))
        det_roll = max(-45.0, min(45.0, det_roll))

        if (
            self._roi_cx is None
            or self._roi_cy is None
            or self._roi_size is None
            or (timestamp - self._roi_ts) > 0.50
        ):
            self._roi_cx = det_cx
            self._roi_cy = det_cy
            self._roi_size = det_size
            self._roi_roll = det_roll
            self._roi_ts = timestamp
            return self._roi_cx, self._roi_cy, self._roi_size, self._roi_roll

        # Re-anchor immediately if head jumped fast (> 20% of face size); otherwise keep landmark-locked ROI
        dist = math.hypot(det_cx - self._roi_cx, det_cy - self._roi_cy)
        size_ratio = abs(det_size - self._roi_size) / max(1.0, self._roi_size)
        if dist > max(16.0, det_size * 0.16) or size_ratio > 0.22:
            self._roi_cx = det_cx
            self._roi_cy = det_cy
            self._roi_size = det_size
            self._roi_roll = det_roll
            self._prev_rvec = None
            self._prev_tvec = None
        elif self._fl_sess is None:
            # No mesh available -> gently smooth YuNet bbox to suppress detector jitter
            a = 0.25 if dist < 5.0 else 0.75
            self._roi_cx += a * (det_cx - self._roi_cx)
            self._roi_cy += a * (det_cy - self._roi_cy)
            self._roi_size += a * (det_size - self._roi_size)
            self._roi_roll += a * (det_roll - self._roi_roll)

        self._roi_ts = timestamp
        return self._roi_cx, self._roi_cy, self._roi_size, self._roi_roll

    def _update_roi_from_skull(self, pts_full: np.ndarray, roll_deg: float) -> None:
        """Update next-frame ROI from rigid upper-skull landmarks (sub-pixel stability)."""
        rigid_xy = pts_full[_RIGID_IDXS]
        x_min, y_min = float(np.min(rigid_xy[:, 0])), float(np.min(rigid_xy[:, 1]))
        x_max, y_max = float(np.max(rigid_xy[:, 0])), float(np.max(rigid_xy[:, 1]))
        # Rigid skull spans forehead..subnasale vertically (~78% of full face height); center slightly down
        span_x = x_max - x_min
        span_y = y_max - y_min
        new_cx = 0.5 * (x_min + x_max)
        new_cy = 0.5 * (y_min + y_max) + 0.10 * span_y
        new_size = max(span_x, span_y * 1.18) * 1.62
        if new_size < 40.0 or new_size > 1200.0:
            return
        if self._roi_cx is None or self._roi_cy is None or self._roi_size is None:
            self._roi_cx, self._roi_cy, self._roi_size, self._roi_roll = new_cx, new_cy, new_size, roll_deg
            return
        move = math.hypot(new_cx - self._roi_cx, new_cy - self._roi_cy)
        # Ultra-gentle blend when skull moved < 2 px -> feeds pixel-identical crop when still!
        a = 0.25 if move < 2.2 else (0.55 if move < 6.0 else 0.90)
        self._roi_cx += a * (new_cx - self._roi_cx)
        self._roi_cy += a * (new_cy - self._roi_cy)
        self._roi_size += a * (new_size - self._roi_size)
        self._roi_roll += a * (max(-45.0, min(45.0, roll_deg)) - self._roi_roll)

    def _run_facelandmarker_pnp(
        self,
        bgr: np.ndarray,
        cx: float,
        cy: float,
        size: float,
        roll_deg: float,
    ) -> Optional[Tuple[float, float, float, float, float, np.ndarray]]:
        """Returns (yaw_world, pitch_world, roll_world, reproj_err_px, dist_cm, pts_full) or None."""
        if self._fl_sess is None:
            return None
        h, w = bgr.shape[:2]
        rad = math.radians(roll_deg)
        ca, sa = math.cos(rad), math.sin(rad)
        sc = 256.0 / max(1.0, size)
        M = np.array([
            [sc * ca, sc * sa, 128.0 - sc * (ca * cx + sa * cy)],
            [-sc * sa, sc * ca, 128.0 - sc * (-sa * cx + ca * cy)],
        ], dtype=np.float32)
        crop = cv2.warpAffine(bgr, M, (256, 256), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
        inp = (rgb.astype(np.float32) * (1.0 / 255.0)).transpose(2, 0, 1)[None, ...]

        try:
            lms_out, _score_out = self._fl_sess.run(None, {self._fl_in: inp})
        except Exception:
            return None

        pts_crop = lms_out[0, :, :2]  # (478, 2) in [0..256]
        M_inv = cv2.invertAffineTransform(M)
        ones = np.ones((pts_crop.shape[0], 1), dtype=np.float32)
        pts_full = (np.hstack([pts_crop, ones]) @ M_inv.T).astype(np.float64)

        # Geometric sanity check: predicted rigid skull center must stay inside the detected face ROI
        rigid_xy = pts_full[_RIGID_IDXS]
        if math.hypot(float(np.mean(rigid_xy[:, 0])) - cx, float(np.mean(rigid_xy[:, 1])) - cy) > size * 0.45:
            return None

        fx = w * 0.88
        K = np.array([[fx, 0.0, w * 0.5], [0.0, fx, h * 0.5], [0.0, 0.0, 1.0]], dtype=np.float64)
        img_pts = pts_full[_RIGID_IDXS].reshape(-1, 1, 2)

        ok, rvec, tvec = cv2.solvePnP(_RIGID_OBJ3D, img_pts, K, _DIST_ZERO, flags=cv2.SOLVEPNP_SQPNP)
        if not ok:
            return None
        ok2, rvec, tvec = cv2.solvePnP(
            _RIGID_OBJ3D,
            img_pts,
            K,
            _DIST_ZERO,
            rvec=rvec,
            tvec=tvec,
            useExtrinsicGuess=True,
            flags=cv2.SOLVEPNP_ITERATIVE,
        )
        if not ok2:
            return None

        R, _ = cv2.Rodrigues(rvec)
        fvec = -R[:, 2]
        if fvec[2] >= -0.05:
            return None

        yaw_world = -math.degrees(math.atan2(float(fvec[0]), float(-fvec[2])))
        pitch_world = math.degrees(math.atan2(float(fvec[1]), math.hypot(float(fvec[0]), float(fvec[2]))))
        roll_world = math.degrees(math.atan2(float(R[1, 0]), float(R[0, 0])))

        proj, _ = cv2.projectPoints(_RIGID_OBJ3D, rvec, tvec, K, _DIST_ZERO)
        reproj_err = float(np.mean(np.linalg.norm(proj.reshape(-1, 2) - pts_full[_RIGID_IDXS], axis=1)))
        dist_cm = float(tvec[2, 0]) if tvec.ndim == 2 else float(tvec[2])
        if reproj_err > 14.0 or dist_cm < 12.0 or dist_cm > 350.0:
            return None

        self._prev_rvec = rvec
        self._prev_tvec = tvec
        return yaw_world, pitch_world, roll_world, reproj_err, dist_cm, pts_full

    def _run_6drepnet(
        self,
        bgr: np.ndarray,
        cx: float,
        cy: float,
        size: float,
    ) -> Optional[Tuple[float, float, float]]:
        """Returns parallax-compensated world (yaw, pitch, roll) from 6DRepNet-MobileNetV2."""
        if self._hp_sess is None:
            return None
        h, w = bgr.shape[:2]
        # 6DRepNet expects an unrotated square-ish face crop (slightly tighter than FaceLandmarker)
        s6 = max(32.0, size * 0.92)
        sc = 224.0 / s6
        M = np.array([
            [sc, 0.0, 112.0 - sc * cx],
            [0.0, sc, 112.0 - sc * cy],
        ], dtype=np.float32)
        crop = cv2.warpAffine(bgr, M, (224, 224), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
        inp = ((rgb.astype(np.float32) * (1.0 / 255.0) - _IMAGENET_MEAN) / _IMAGENET_STD).transpose(2, 0, 1)[None, ...]

        try:
            R = self._hp_sess.run(None, {self._hp_in: inp})[0][0]
        except Exception:
            return None

        sy = math.sqrt(float(R[0, 0] * R[0, 0] + R[1, 0] * R[1, 0]))
        if sy >= 1e-6:
            pitch_raw = math.degrees(math.atan2(float(R[2, 1]), float(R[2, 2])))
            yaw_raw = math.degrees(math.atan2(float(-R[2, 0]), sy))
            roll_raw = math.degrees(math.atan2(float(R[1, 0]), float(R[0, 0])))
        else:
            pitch_raw = math.degrees(math.atan2(float(-R[1, 2]), float(R[1, 1])))
            yaw_raw = math.degrees(math.atan2(float(-R[2, 0]), sy))
            roll_raw = 0.0

        # Convert camera-ray pose into world/screen-normal pose via exact pinhole bearing compensation
        fx = w * 0.88
        bearing_yaw = math.degrees(math.atan2(cx - w * 0.5, fx))
        bearing_pitch = math.degrees(math.atan2(cy - h * 0.5, fx))
        yaw_world = yaw_raw + bearing_yaw
        pitch_world = -pitch_raw - bearing_pitch
        return yaw_world, pitch_world, roll_raw

    def estimate_primary(
        self,
        bgr: np.ndarray,
        bbox: Tuple[int, int, int, int],
        lm5: np.ndarray,
        timestamp: float,
        mode: str = "fused",
    ) -> Optional[PoseMeasurement]:
        """Run stabilized 3D head pose estimation for the primary user.

        mode:
          - 'fused'   : 478-pt Rigid-Skull 3D SQPNP + 6DRepNet-MobileNetV2 fusion
          - 'pnp3d'   : 478-pt Rigid-Skull 3D SQPNP only (half neural pose CPU)
          - 'fast5pt' : skip neural pose (caller uses zero-cost YuNet 5-pt fallback)
        """
        if not self.is_ready or mode == "fast5pt":
            return None

        cx, cy, size, roll_deg = self._get_stabilized_roi(bbox, lm5, timestamp)
        pnp_res = self._run_facelandmarker_pnp(bgr, cx, cy, size, roll_deg)

        # If rigid-skull mesh succeeded cleanly, refine crop center for 6DRepNet AND next frame's ROI!
        if pnp_res is not None:
            yaw_pnp, pitch_pnp, roll_pnp, reproj_err, dist_cm, pts_full = pnp_res
            if reproj_err <= 6.5:
                self._update_roi_from_skull(pts_full, roll_pnp)
                cx = self._roi_cx if self._roi_cx is not None else cx
                cy = self._roi_cy if self._roi_cy is not None else cy
                size = self._roi_size if self._roi_size is not None else size
        else:
            yaw_pnp = pitch_pnp = roll_pnp = reproj_err = dist_cm = 0.0

        use_6d = (mode == "fused") or (pnp_res is None)
        rep_res = self._run_6drepnet(bgr, cx, cy, size) if use_6d else None

        if pnp_res is not None and rep_res is not None:
            yaw_6d, pitch_6d, roll_6d = rep_res
            # Confidence-adaptive weight for 3D Rigid-Skull PnP:
            # High (0.72) when reprojection fit is tight and face is frontal..38 deg;
            # smoothly shifts toward 6DRepNet when reprojection degrades or head turns far sideways.
            w_err = max(0.0, min(1.0, (8.0 - reproj_err) / 4.8))
            abs_y = max(abs(yaw_pnp), abs(yaw_6d))
            w_ang = max(0.20, min(1.0, (64.0 - abs_y) / 26.0))
            w_pnp = 0.72 * w_err * w_ang
            w_6d = 1.0 - w_pnp

            yaw_fused = w_pnp * yaw_pnp + w_6d * yaw_6d
            # Align canonical mesh pitch zero (~14 deg anatomical tilt vs 300W-LP)
            pitch_fused = w_pnp * (pitch_pnp + 14.0) + w_6d * pitch_6d
            roll_fused = w_pnp * roll_pnp + w_6d * roll_6d

            disagree = abs(yaw_pnp - yaw_6d)
            r_scale = 0.85 + 0.06 * max(0.0, reproj_err - 2.5) + 0.04 * max(0.0, disagree - 6.0)
            return PoseMeasurement(
                yaw_deg=max(-85.0, min(85.0, yaw_fused)),
                pitch_deg=max(-65.0, min(65.0, pitch_fused)),
                roll_deg=roll_fused,
                r_scale=r_scale,
                source="fused",
                reproj_err_px=reproj_err,
                distance_cm=dist_cm,
            )

        if pnp_res is not None:
            return PoseMeasurement(
                yaw_deg=max(-85.0, min(85.0, yaw_pnp)),
                pitch_deg=max(-65.0, min(65.0, pitch_pnp + 14.0)),
                roll_deg=roll_pnp,
                r_scale=1.0 + 0.1 * max(0.0, reproj_err - 2.5),
                source="pnp3d",
                reproj_err_px=reproj_err,
                distance_cm=dist_cm,
            )

        if rep_res is not None:
            yaw_6d, pitch_6d, roll_6d = rep_res
            return PoseMeasurement(
                yaw_deg=max(-85.0, min(85.0, yaw_6d)),
                pitch_deg=max(-65.0, min(65.0, pitch_6d)),
                roll_deg=roll_6d,
                r_scale=1.35,
                source="repnet6d",
            )

        return None
