from __future__ import annotations

import math
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

import cv2
import numpy as np

from .config import AppConfig, MODELS_DIR, OWNER_EMB_PATH
from .head_pose import AdaptivePoseKalman, FrontierHeadPoseEstimator
from .i18n import t


@dataclass
class DetectedFace:
    bbox: Tuple[int, int, int, int]  # x, y, w, h
    landmarks: np.ndarray  # shape (5, 2): re, le, nose, mr, ml
    score: float
    yaw_deg: float  # negative = user looking LEFT, positive = user looking RIGHT
    pitch_deg: float  # negative = looking UP, positive = looking DOWN
    area: float
    center_x: float
    center_y: float
    raw_row: np.ndarray  # original 15-element YuNet row for SFace alignCrop
    owner_similarity: Optional[float] = None
    is_owner: Optional[bool] = None
    role: str = "unknown"  # primary | stranger | passerby
    is_looking: bool = False
    direction: str = "正后方"  # 左侧 | 右侧 | 正后方


@dataclass
class VisionResult:
    timestamp: float
    width: int
    height: int
    faces: List[DetectedFace] = field(default_factory=list)
    primary_face: Optional[DetectedFace] = None
    strangers_looking: List[DetectedFace] = field(default_factory=list)
    strangers_all: List[DetectedFace] = field(default_factory=list)
    user_present: bool = False
    owner_present: bool = False
    primary_yaw_deg: float = 0.0
    primary_pitch_deg: float = 0.0
    primary_looking_at_screen: bool = False
    stranger_direction: str = ""
    owner_enrolled: bool = False
    owner_samples: int = 0
    inference_ms: float = 0.0
    pose_backend: str = "5pt"
    detect_size: Tuple[int, int] = (640, 480)


class VisionEngine:
    """YuNet detector + Frontier 3D Head Pose (478-pt Rigid-Skull SQPNP + 6DRepNet-MNv2) + SFace recognizer."""

    def __init__(self, models_dir: Path = MODELS_DIR) -> None:
        # Cap OpenCV thread pool to 2 to avoid 12-core barrier overhead (~3.5x lower CPU with same FPS)
        try:
            cv2.setNumThreads(2)
        except Exception:
            pass
        self._lock = threading.Lock()
        yunet_path = models_dir / "face_detection_yunet_2023mar.onnx"
        sface_path = models_dir / "face_recognition_sface_2021dec.onnx"

        if not yunet_path.is_file():
            raise FileNotFoundError(f"Missing YuNet model: {yunet_path}")
        self._detector = cv2.FaceDetectorYN.create(
            str(yunet_path),
            "",
            (640, 480),
            score_threshold=0.60,
            nms_threshold=0.30,
            top_k=20,
        )
        self._input_size = (640, 480)

        self._recognizer = None
        if sface_path.is_file():
            try:
                self._recognizer = cv2.FaceRecognizerSF.create(str(sface_path), "")
            except Exception:
                self._recognizer = None

        self._pose_estimator = FrontierHeadPoseEstimator(models_dir)
        self._owner_embeddings: Optional[np.ndarray] = None  # shape (N, 128)
        self._load_owner_embeddings()

        self._yaw_filter = AdaptivePoseKalman(r_meas=0.55, q_still=0.25, q_move=480.0)
        self._pitch_filter = AdaptivePoseKalman(r_meas=0.70, q_still=0.30, q_move=420.0)
        self._smooth_yaw: Optional[float] = None
        self._smooth_pitch: Optional[float] = None
        self._last_primary_ts: float = 0.0
        self._last_sface_ts: float = 0.0
        self._last_pose_source: str = ""
        self._frame_idx = 0
        self._cached_sims: List[Tuple[float, float, float, bool]] = []  # (cx, cy, sim, is_owner)

    @property
    def has_recognizer(self) -> bool:
        return self._recognizer is not None

    @property
    def owner_sample_count(self) -> int:
        if self._owner_embeddings is None:
            return 0
        return int(self._owner_embeddings.shape[0])

    def _load_owner_embeddings(self) -> None:
        if OWNER_EMB_PATH.is_file():
            try:
                arr = np.load(str(OWNER_EMB_PATH))
                if arr.ndim == 2 and arr.shape[0] > 0:
                    self._owner_embeddings = arr.astype(np.float32)
            except Exception:
                self._owner_embeddings = None

    def clear_owner_embeddings(self) -> None:
        with self._lock:
            self._owner_embeddings = None
            if OWNER_EMB_PATH.is_file():
                try:
                    OWNER_EMB_PATH.unlink()
                except Exception:
                    pass

    def enroll_owner_from_frame(self, frame_img: np.ndarray, replace: bool = False) -> Tuple[bool, str, int]:
        """Extract SFace embedding from the largest face in an IR or RGB frame and store as owner."""
        if self._recognizer is None:
            return False, t("未加载 SFace 模型，无法录入人脸"), self.owner_sample_count

        bgr = frame_img if (frame_img.ndim == 3 and frame_img.shape[2] == 3) else cv2.cvtColor(frame_img, cv2.COLOR_GRAY2BGR)
        h, w = bgr.shape[:2]
        with self._lock:
            self._ensure_input_size(w, h)
            self._detector.setScoreThreshold(0.55)
            _, raw_faces = self._detector.detect(bgr)
            if raw_faces is None or len(raw_faces) == 0:
                return False, t("当前画面未检测到人脸，请正对摄像头"), self.owner_sample_count
            if len(raw_faces) > 1:
                return False, t("画面中检测到多张人脸，请确保只有您本人在镜头前"), self.owner_sample_count

            row = raw_faces[0]
            aligned = self._recognizer.alignCrop(bgr, row)
            feat = self._recognizer.feature(aligned).astype(np.float32)
            norm = float(np.linalg.norm(feat))
            if norm > 1e-6:
                feat = feat / norm

            if replace or self._owner_embeddings is None:
                self._owner_embeddings = feat.reshape(1, -1)
            else:
                self._owner_embeddings = np.vstack([self._owner_embeddings, feat.reshape(1, -1)])
                if self._owner_embeddings.shape[0] > 12:
                    self._owner_embeddings = self._owner_embeddings[-12:]

            OWNER_EMB_PATH.parent.mkdir(parents=True, exist_ok=True)
            np.save(str(OWNER_EMB_PATH), self._owner_embeddings)
            cnt = int(self._owner_embeddings.shape[0])
            return True, t("已录入本人面部特征（共 {cnt} 组样本）", cnt=cnt), cnt

    def _ensure_input_size(self, w: int, h: int) -> None:
        if self._input_size != (w, h):
            self._detector.setInputSize((w, h))
            self._input_size = (w, h)

    @staticmethod
    def _estimate_pose(lm: np.ndarray) -> Tuple[float, float]:
        """Estimate roll-compensated user-centric head yaw & pitch (degrees) from YuNet 5 landmarks."""
        rx, ry = float(lm[0, 0]), float(lm[0, 1])  # subject's right eye
        lx, ly = float(lm[1, 0]), float(lm[1, 1])  # subject's left eye
        nx, ny = float(lm[2, 0]), float(lm[2, 1])  # nose tip
        mrx, mry = float(lm[3, 0]), float(lm[3, 1])
        mlx, mly = float(lm[4, 0]), float(lm[4, 1])

        dx_eye = lx - rx
        dy_eye = ly - ry
        eye_dist = max(1.0, math.hypot(dx_eye, dy_eye))
        # Eye-axis unit vector u (subject right->left) and perpendicular downward face axis v
        ux, uy = dx_eye / eye_dist, dy_eye / eye_dist
        vx, vy = -uy, ux

        eye_mid_x = 0.5 * (rx + lx)
        eye_mid_y = 0.5 * (ry + ly)
        mouth_mid_x = 0.5 * (mrx + mlx)
        mouth_mid_y = 0.5 * (mry + mly)

        # Roll-compensated horizontal offset of nose from eye-mouth centerline
        face_mid_x = 0.62 * eye_mid_x + 0.38 * mouth_mid_x
        face_mid_y = 0.62 * eye_mid_y + 0.38 * mouth_mid_y
        proj_x = (nx - face_mid_x) * ux + (ny - face_mid_y) * uy
        r_yaw = proj_x / eye_dist
        yaw_deg = -math.degrees(math.atan2(r_yaw * 1.48, 1.0))

        # Roll-compensated vertical pitch between eyes and mouth
        em_dist = max(1.0, (mouth_mid_x - eye_mid_x) * vx + (mouth_mid_y - eye_mid_y) * vy)
        nose_drop = (nx - eye_mid_x) * vx + (ny - eye_mid_y) * vy
        r_pitch = (nose_drop / em_dist) - 0.46
        pitch_deg = max(-55.0, min(55.0, r_pitch * 85.0))
        return float(yaw_deg), float(pitch_deg)

    def _match_owner(self, bgr: np.ndarray, row: np.ndarray) -> Optional[float]:
        if self._recognizer is None or self._owner_embeddings is None:
            return None
        try:
            aligned = self._recognizer.alignCrop(bgr, row)
            feat = self._recognizer.feature(aligned).astype(np.float32).reshape(-1)
            norm = float(np.linalg.norm(feat))
            if norm > 1e-6:
                feat = feat / norm
            sims = self._owner_embeddings @ feat
            return float(np.max(sims))
        except Exception:
            return None

    def process(
        self,
        enhanced_gray: np.ndarray,
        cfg: AppConfig,
        timestamp: float,
        preview_active: bool = False,
        bgr_frame: Optional[np.ndarray] = None,
    ) -> VisionResult:
        t0 = cv2.getTickCount()
        if bgr_frame is not None and bgr_frame.ndim == 3 and bgr_frame.shape[2] == 3:
            bgr = bgr_frame
        else:
            bgr = cv2.cvtColor(enhanced_gray, cv2.COLOR_GRAY2BGR)
        h, w = bgr.shape[:2]

        # Optional 320x240 downscaled YuNet detection (~65% less YuNet CPU);
        # 3D pose & SFace still crop from full native 640x480 bgr!
        if cfg.camera.low_res_detect and w >= 480 and h >= 360:
            det_w, det_h = w // 2, h // 2
            det_img = cv2.resize(bgr, (det_w, det_h), interpolation=cv2.INTER_AREA)
            sx, sy = float(w) / det_w, float(h) / det_h
        else:
            det_w, det_h = w, h
            det_img = bgr
            sx, sy = 1.0, 1.0

        with self._lock:
            self._frame_idx += 1
            self._ensure_input_size(det_w, det_h)
            self._detector.setScoreThreshold(float(cfg.camera.face_score_threshold))
            _, raw_faces = self._detector.detect(det_img)

            faces: List[DetectedFace] = []
            if raw_faces is not None:
                for raw_r in raw_faces:
                    row = raw_r.astype(np.float32, copy=True)
                    if sx != 1.0 or sy != 1.0:
                        row[0] *= sx; row[1] *= sy; row[2] *= sx; row[3] *= sy
                        row[4:14:2] *= sx
                        row[5:14:2] *= sy
                    x, y, fw, fh = int(round(row[0])), int(round(row[1])), int(round(row[2])), int(round(row[3]))
                    if fw < cfg.camera.min_face_size_px or fh < cfg.camera.min_face_size_px:
                        continue
                    lm = row[4:14].reshape(5, 2).astype(np.float32)
                    yaw, pitch = self._estimate_pose(lm)
                    score = float(row[14])
                    faces.append(
                        DetectedFace(
                            bbox=(x, y, fw, fh),
                            landmarks=lm,
                            score=score,
                            yaw_deg=yaw,
                            pitch_deg=pitch,
                            area=float(fw * fh),
                            center_x=x + fw * 0.5,
                            center_y=y + fh * 0.5,
                            raw_row=row,
                        )
                    )

            owner_available = (
                self._recognizer is not None
                and self._owner_embeddings is not None
            )
            need_away_owner = (
                (cfg.privacy_alert.enabled and cfg.privacy_alert.trigger_scope == "away_only")
                or (cfg.stranger_capture.enabled and cfg.stranger_capture.only_when_away)
            )
            owner_ready = owner_available and (
                cfg.privacy_alert.use_owner_recognition or need_away_owner
            )

            if owner_ready and faces:
                # Wall-clock adaptive SFace verification cadence:
                # When low-freq mode is on & single owner sits stably, verify every 1.6s;
                # any new face, face count change, or movement > 26px triggers immediate SFace!
                all_cached_owner = (
                    len(self._cached_sims) == len(faces)
                    and len(faces) == 1
                    and all(is_own for _, _, _, is_own in self._cached_sims)
                )
                sface_interval = 1.6 if (cfg.camera.sface_low_freq and all_cached_owner) else 0.28
                due_sface = (timestamp - self._last_sface_ts) >= sface_interval or (len(self._cached_sims) != len(faces))
                ran_any = False
                new_cache = []
                for f in faces:
                    sim = None
                    if not due_sface:
                        for cx, cy, csim, _is_own in self._cached_sims:
                            if math.hypot(f.center_x - cx, f.center_y - cy) < 26.0:
                                sim = csim
                                break
                    if sim is None:
                        sim = self._match_owner(bgr, f.raw_row)
                        ran_any = True
                    f.owner_similarity = sim
                    if sim is not None:
                        is_own = sim >= float(cfg.privacy_alert.owner_match_threshold)
                        f.is_owner = is_own
                        new_cache.append((f.center_x, f.center_y, sim, is_own))
                if ran_any:
                    self._last_sface_ts = timestamp
                self._cached_sims = new_cache
            elif not faces:
                self._cached_sims = []
                self._last_sface_ts = 0.0

            owner_cnt = self.owner_sample_count

        # Classify primary user vs strangers
        primary: Optional[DetectedFace] = None
        strangers_all: List[DetectedFace] = []
        strangers_looking: List[DetectedFace] = []
        owner_present = False

        if faces:
            if owner_ready:
                owners = [f for f in faces if f.is_owner]
                non_owners = [f for f in faces if not f.is_owner]
                if owners:
                    owner_present = True
                    owners.sort(key=lambda f: f.area, reverse=True)
                    primary = owners[0]
                    primary.role = "primary"
                    # Extra faces beyond primary owner
                    for extra in owners[1:]:
                        extra.role = "primary"
                    strangers_all = non_owners
                else:
                    # Only non-owner faces visible
                    non_owners.sort(key=lambda f: f.area, reverse=True)
                    solo_away = (
                        cfg.privacy_alert.solo_stranger_triggers
                        or cfg.privacy_alert.use_owner_recognition
                        or need_away_owner
                    )
                    if solo_away:
                        strangers_all = non_owners
                    else:
                        primary = non_owners[0]
                        primary.role = "primary"
                        strangers_all = non_owners[1:]
            else:
                # Default Glance-style mode: largest centered foreground face = primary user, any other face = stranger
                def prominence(f: DetectedFace) -> float:
                    dist_center = abs(f.center_x - w * 0.5) / max(1.0, w * 0.5)
                    return f.area * (1.15 - 0.30 * dist_center)

                faces.sort(key=prominence, reverse=True)
                primary = faces[0]
                primary.role = "primary"
                owner_present = True
                strangers_all = faces[1:]

        # Evaluate looking state and direction for primary & strangers
        yaw_lim = float(cfg.privacy_alert.stranger_yaw_limit_deg)
        req_look = bool(cfg.privacy_alert.require_looking_at_screen)
        ref_x = primary.center_x if primary is not None else (w * 0.5)

        for sf in strangers_all:
            sf.is_looking = (not req_look) or (abs(sf.yaw_deg) <= yaw_lim and abs(sf.pitch_deg) <= 42.0)
            sf.role = "stranger" if sf.is_looking else "passerby"
            # User-centric direction (raw image +x is user's LEFT!)
            dx = sf.center_x - ref_x
            if dx > max(28.0, w * 0.06):
                sf.direction = t("左侧")
            elif dx < -max(28.0, w * 0.06):
                sf.direction = t("右侧")
            else:
                sf.direction = t("正后方")
            if sf.is_looking:
                strangers_looking.append(sf)

        # Resolve effective head pose mode (auto = full 3D-PnP+6DRepNet only when Smart Display or Preview is active)
        cfg_pose_mode = str(cfg.camera.head_pose_mode or "auto")
        if cfg_pose_mode == "auto":
            eff_pose_mode = "fused" if (cfg.smart_display.enabled or preview_active) else "fast5pt"
        else:
            eff_pose_mode = cfg_pose_mode

        # Primary user frontier 3D pose (478-pt Rigid-Skull SQPNP + 6DRepNet-MNv2) + zero-hysteresis Kalman
        user_present = primary is not None
        primary_looking = False
        active_pose_backend = "5pt"
        if primary is not None:
            if self._last_primary_ts > 0.0 and (timestamp - self._last_primary_ts) > 0.65:
                self._yaw_filter.reset()
                self._pitch_filter.reset()
                self._pose_estimator.reset_tracking()
            self._last_primary_ts = timestamp

            raw_yaw = primary.yaw_deg
            raw_pitch = primary.pitch_deg
            r_scale = 2.4  # fallback 5-pt variance multiplier if neural pose skipped/unavailable
            pm = None
            if eff_pose_mode != "fast5pt":
                with self._lock:
                    pm = self._pose_estimator.estimate_primary(
                        bgr, primary.bbox, primary.landmarks, timestamp, mode=eff_pose_mode
                    )
            if pm is not None:
                raw_yaw = pm.yaw_deg
                raw_pitch = pm.pitch_deg
                r_scale = pm.r_scale
                active_pose_backend = pm.source
            else:
                active_pose_backend = "5pt"

            if self._last_pose_source and self._last_pose_source != active_pose_backend:
                self._yaw_filter.reset()
                self._pitch_filter.reset()
                if active_pose_backend == "5pt":
                    self._pose_estimator.reset_tracking()
            self._last_pose_source = active_pose_backend

            self._smooth_yaw = self._yaw_filter.update(raw_yaw, timestamp, r_scale=r_scale)
            self._smooth_pitch = self._pitch_filter.update(raw_pitch, timestamp, r_scale=r_scale)
            # Sync stabilized pose onto primary face so preview HUD, gauge, radar, and Smart Display match
            primary.yaw_deg = self._smooth_yaw
            primary.pitch_deg = self._smooth_pitch
            rel_yaw = self._smooth_yaw - float(cfg.smart_display.center_yaw_deg)
            primary_looking = (
                abs(rel_yaw) <= float(cfg.smart_display.away_yaw_threshold_deg)
                and abs(self._smooth_pitch) <= 45.0
            )
            primary.is_looking = primary_looking
        else:
            if self._last_primary_ts > 0.0 and (timestamp - self._last_primary_ts) > 0.65:
                self._yaw_filter.reset()
                self._pitch_filter.reset()
                self._pose_estimator.reset_tracking()
                self._smooth_yaw = None
                self._smooth_pitch = None
                self._last_pose_source = ""

        stranger_dir = ""
        if strangers_looking:
            dirs = []
            for sf in strangers_looking:
                if sf.direction not in dirs:
                    dirs.append(sf.direction)
            stranger_dir = " / ".join(dirs)

        elapsed_ms = (cv2.getTickCount() - t0) * 1000.0 / cv2.getTickFrequency()
        return VisionResult(
            timestamp=timestamp,
            width=w,
            height=h,
            faces=faces,
            primary_face=primary,
            strangers_looking=strangers_looking,
            strangers_all=strangers_all,
            user_present=user_present,
            owner_present=owner_present,
            primary_yaw_deg=float(self._smooth_yaw or 0.0),
            primary_pitch_deg=float(self._smooth_pitch or 0.0),
            primary_looking_at_screen=primary_looking,
            stranger_direction=stranger_dir,
            owner_enrolled=owner_cnt > 0,
            owner_samples=owner_cnt,
            inference_ms=elapsed_ms,
            pose_backend=active_pose_backend,
            detect_size=(det_w, det_h),
        )


def render_annotated_preview(
    image: np.ndarray,
    vision: VisionResult,
    cfg: AppConfig,
    mirror: bool = True,
) -> np.ndarray:
    """Render annotated BGR preview image for both grayscale IR and color RGB frames."""
    is_color = (image.ndim == 3 and image.shape[2] == 3)
    bgr = image.copy() if is_color else cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    h, w = bgr.shape[:2]
    if mirror:
        bgr = cv2.flip(bgr, 1)

    def mx(x: float) -> int:
        return int(round((w - 1 - x) if mirror else x))

    for f in vision.faces:
        bx, by, bw, bh = f.bbox
        if mirror:
            x1 = max(0, w - (bx + bw))
            x2 = min(w - 1, w - bx)
        else:
            x1 = max(0, bx)
            x2 = min(w - 1, bx + bw)
        y1 = max(0, by)
        y2 = min(h - 1, by + bh)

        if f.role == "primary":
            color = (165, 200, 0)  # Teal-green in BGR
            rel_y = f.yaw_deg - float(cfg.smart_display.center_yaw_deg)
            tag = f"User  Yaw:{rel_y:+.0f}"
            if f.owner_similarity is not None:
                tag += f"  ID:{f.owner_similarity:.2f}"
        elif f.role == "stranger":
            color = (60, 60, 240)  # Coral-red alert
            tag = f"Attention ({f.direction})  Yaw:{f.yaw_deg:+.0f}"
            if f.owner_similarity is not None:
                tag += f"  ID:{f.owner_similarity:.2f}"
        else:
            color = (40, 175, 245)  # Amber passerby
            tag = f"Passerby  Yaw:{f.yaw_deg:+.0f}"

        cv2.rectangle(bgr, (x1, y1), (x2, y2), color, 2)
        for pt in f.landmarks:
            cv2.circle(bgr, (mx(pt[0]), int(round(pt[1]))), 2, color, -1)

        ty = max(18, y1 - 8)
        cv2.putText(bgr, tag, (x1, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(bgr, tag, (x1, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.50, color, 1, cv2.LINE_AA)

    mode_tag = "RGB" if is_color else "10-bit IR"
    hud = f"{w}x{h} {mode_tag} | Faces:{len(vision.faces)} | {vision.inference_ms:.1f}ms"
    cv2.putText(bgr, hud, (10, h - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (0, 0, 0), 3, cv2.LINE_AA)
    cv2.putText(bgr, hud, (10, h - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (210, 220, 220), 1, cv2.LINE_AA)
    return bgr
