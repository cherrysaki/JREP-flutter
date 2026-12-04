# -*- coding: utf-8 -*-
"""
統合モニター: Medical VPG (FFT HR + 血圧) + 瞬き・虹彩追跡 + GAS送信
カメラ1台共有版 — ボタン上部・スクロール不要レイアウト
"""

import sys
from pathlib import Path
from importlib.metadata import version, PackageNotFoundError
from libs.face_recording import FaceRawRecorder
import time
import math
import threading
import subprocess
import numpy as np
import cv2
from scipy import signal
from collections import deque

from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QMessageBox, QFrame,
    QSpinBox, QGroupBox, QLineEdit, QSizePolicy
)
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QImage, QPixmap

from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure

import requests

try:
    from face import FaceLandmarksDetector
    from iris import IrisDetector
    IRIS_OK = True
except ImportError:
    try:
        from libs.face import FaceLandmarksDetector
        from libs.iris import IrisDetector
        IRIS_OK = True
    except ImportError:
        IRIS_OK = False
        print("⚠ face.py / iris.py が見つかりません。虹彩機能は無効です。")

# ==============================================================
# 設定
# ==============================================================
CAMERA_INDEX          = 1      # まず試すカメラ番号
GAS_URL               = "https://script.google.com/macros/s/AKfycbyGJFZh7AWT2iZyngQ89d8_zcZqndLFlXsmpF9_FnEl7YOe1c9nE6V-QsYj66TGNXU4gg/exec"
# gas/Code.gs の SHARED_SECRET と同じ値を設定すると、送信ペイロードに
# token を付与して認証する。空文字なら付与しない（初期状態）。
GAS_SHARED_SECRET     = ""
FACE_RAW_OUTPUT_DIR   = Path(__file__).resolve().parent / "focus_data" / "face_raw"
SEND_INTERVAL         = 60
BLINK_WINDOW_SEC      = 60
BLINK_FALSE_THRESHOLD = 10
DROWSY_WINDOW_SEC     = 30
EAR_DROWSY_THRESHOLD  = 0.19
ABSENCE_THRESHOLD_SEC = 10.0
NOT_FOCUSED_NOTIFY_DELAY_SEC = 120.0
NOT_FOCUSED_NOTIFY_COOLDOWN_SEC = 600.0
FACE_CLOSE_AREA_RATIO_THRESHOLD = 0.20
FACE_CLOSE_NOTIFY_DELAY_SEC = 20.0
FACE_CLOSE_NOTIFY_COOLDOWN_SEC = 3600.0

# ==============================================================
# 集中スコアリング（emyu.py の compute_concentration_score を移植）
# 頭の向き・視線位置/揺れ・眠気・EAR・瞬き頻度を組み合わせた0-100点スコア。
# all2.pyの瞬き回数のみのis_focused判定を置き換える。
# ==============================================================
SMOOTHING_WINDOW = 5            # スコア用の移動平均フレーム数（emyu.pyと同じ）
CONCENTRATION_FOCUS_THRESHOLD = 60  # このスコア以上を「集中している」とみなす

# MediaPipe FaceMesh (refine_landmarks=True) のランドマーク番号。
# libs/face.py の FaceLandmarksDetector はこの並びのランドマークを返すため、
# emyu.pyと同じ番号がそのまま使える。
NOSE_TIP = 1
CHIN = 152
LEFT_EYE_OUTER = 33
LEFT_EYE_INNER = 133
RIGHT_EYE_INNER = 362
RIGHT_EYE_OUTER = 263
LEFT_EYE_UP = 159
LEFT_EYE_DOWN = 145
RIGHT_EYE_UP = 386
RIGHT_EYE_DOWN = 374
LEFT_MOUTH = 61
RIGHT_MOUTH = 291
LEFT_IRIS = [474, 475, 476, 477]
RIGHT_IRIS = [469, 470, 471, 472]

# solvePnP用の一般的な顔の3Dモデル座標（emyu.pyと同じ値）
FACE_3D = np.array([
    [0.0, 0.0, 0.0],
    [0.0, -63.6, -12.5],
    [-43.3, 32.7, -26.0],
    [43.3, 32.7, -26.0],
    [-28.9, -28.9, -24.1],
    [28.9, -28.9, -24.1],
], dtype=np.float64)


def _lm(det, idx):
    # det は (N,3) のピクセル座標ndarray（libs/face.py参照）
    return det[idx][:2].astype(np.float64)


def rotation_matrix_to_euler_angles(R):
    sy = math.sqrt(R[0, 0] ** 2 + R[1, 0] ** 2)
    singular = sy < 1e-6
    if not singular:
        x = math.atan2(R[2, 1], R[2, 2])
        y = math.atan2(-R[2, 0], sy)
        z = math.atan2(R[1, 0], R[0, 0])
    else:
        x = math.atan2(-R[1, 2], R[1, 1])
        y = math.atan2(-R[2, 0], sy)
        z = 0
    return np.degrees([x, y, z])


def get_head_pose_from_det(det, width, height):
    needed = [NOSE_TIP, CHIN, LEFT_EYE_OUTER, RIGHT_EYE_OUTER, LEFT_MOUTH, RIGHT_MOUTH]
    if det is None or len(det) <= max(needed):
        return None
    image_points = np.array([_lm(det, i) for i in needed], dtype=np.float64)

    focal_length = width
    center = (width / 2.0, height / 2.0)
    camera_matrix = np.array([
        [focal_length, 0, center[0]],
        [0, focal_length, center[1]],
        [0, 0, 1]
    ], dtype=np.float64)
    dist_coeffs = np.zeros((4, 1), dtype=np.float64)

    success, rotation_vec, translation_vec = cv2.solvePnP(
        FACE_3D, image_points, camera_matrix, dist_coeffs,
        flags=cv2.SOLVEPNP_ITERATIVE
    )
    if not success:
        return None
    rotation_matrix, _ = cv2.Rodrigues(rotation_vec)
    pitch, yaw, roll = rotation_matrix_to_euler_angles(rotation_matrix)
    return {"pitch": float(pitch), "yaw": float(yaw), "roll": float(roll),
            "rotation_vector": rotation_vec, "translation_vector": translation_vec,
            "rotation_matrix": rotation_matrix, "camera_matrix": camera_matrix,
            "distortion_coefficients": dist_coeffs}


def normalize_gaze_point(iris_center, eye_outer, eye_inner, eye_up, eye_down):
    eye_width = np.linalg.norm(eye_outer - eye_inner)
    eye_height = np.linalg.norm(eye_up - eye_down)
    if eye_width < 1e-6 or eye_height < 1e-6:
        return 0.5, 1.0
    x_ratio = np.linalg.norm(iris_center - eye_outer) / eye_width
    y_ratio = np.linalg.norm(iris_center - eye_up) / eye_height
    return x_ratio, y_ratio


def eye_aspect_ratio_from_det(det, outer_idx, inner_idx, up_idx, down_idx):
    # emyu.py と同じ定義のEAR（all2.py既存のcompute_eye_metricsのEARとは別物。
    # スコア式の閾値はこちらのEAR定義に合わせて調整されているため独立して計算する）
    horiz = np.linalg.norm(_lm(det, outer_idx) - _lm(det, inner_idx))
    vert = np.linalg.norm(_lm(det, up_idx) - _lm(det, down_idx))
    if horiz < 1e-6:
        return 0.0
    return float(vert / horiz)


def compute_concentration_score(
    yaw, pitch, roll,
    gaze_x, gaze_y,
    ear, blink_rate_per_min,
    yaw_std, pitch_std,
    gaze_x_std, gaze_y_std,
    drowsy_ratio
):
    head_pose_penalty = (
        min(abs(yaw) / 30.0, 1.0) * 16 +
        min(abs(pitch) / 22.0, 1.0) * 10 +
        min(abs(roll) / 25.0, 1.0) * 4
    )
    head_motion_penalty = (
        min(abs(yaw_std) / 8.0, 1.0) * 18 +
        min(abs(pitch_std) / 6.0, 1.0) * 8
    )

    gx_dev = abs(gaze_x - 0.5)
    gy_dev = abs(gaze_y - 1.0)
    gaze_position_penalty = 0.0
    if gx_dev > 0.18:
        gaze_position_penalty += min((gx_dev - 0.18) / 0.18, 1.0) * 10
    if gy_dev > 0.28:
        gaze_position_penalty += min((gy_dev - 0.28) / 0.25, 1.0) * 8

    gaze_motion_penalty = (
        min(abs(gaze_x_std) / 0.12, 1.0) * 6 +
        min(abs(gaze_y_std) / 0.18, 1.0) * 4
    )

    drowsy_penalty = min(drowsy_ratio / 0.35, 1.0) * 22

    ear_penalty = 0.0
    if ear < 0.17:
        ear_penalty = 14
    elif ear < 0.20:
        ear_penalty = 7

    blink_penalty = 0.0
    if blink_rate_per_min < 4:
        blink_penalty = 5
    elif blink_rate_per_min > 32:
        blink_penalty = 7

    score = 100.0 - (
        head_pose_penalty + head_motion_penalty +
        gaze_position_penalty + gaze_motion_penalty +
        drowsy_penalty + ear_penalty + blink_penalty
    )
    return int(max(0, min(100, round(score))))


# ==============================================================
# VPG 解析
# ==============================================================

def find_minima_times(t, g2):
    x, y = g2.tolist(), t.tolist()
    min_times, min_indices = [], []
    for i in range(len(x) - 2):
        if (x[i+1]-x[i] < 0) and (x[i+2]-x[i+1] >= 0) and (x[i+1] < 0):
            min_times.append(y[i+1]); min_indices.append(i+1)
    return min_times, min_indices

def second_derivative(y, t):
    return np.gradient(np.gradient(y, t, edge_order=2), t, edge_order=2)

def first_two_extrema_on_dd(seg_t, seg_y):
    seg_dd = second_derivative(seg_y, seg_t)
    max_idx, min_idx = [], []
    for i in range(len(seg_dd) - 2):
        if (seg_dd[i+1]-seg_dd[i] > 0) and (seg_dd[i+2]-seg_dd[i+1] <= 0): max_idx.append(i+1)
        if (seg_dd[i+1]-seg_dd[i] < 0) and (seg_dd[i+2]-seg_dd[i+1] >= 0): min_idx.append(i+1)
    def get(lst, n): return (seg_t[lst[n]], seg_dd[lst[n]]) if len(lst) > n else None
    return get(max_idx,0), get(min_idx,0), get(max_idx,1), get(min_idx,1), seg_dd

def compute_all_cycles_features(t, g2):
    _, min_idx = find_minima_times(t, g2)
    results = []
    for k in range(len(min_idx) - 1):
        i0, i1 = min_idx[k], min_idx[k+1]
        T = t[i1] - t[i0]
        if T <= 0: continue
        hr_seg = int(60.0 / T)
        if hr_seg < 40 or hr_seg > 200: continue
        seg_t, seg_y = t[i0:i1+1], g2[i0:i1+1]
        if len(seg_t) < 5: continue
        a, b, c, d, seg_dd = first_two_extrema_on_dd(seg_t, seg_y)
        def tv(x): return (x[0], x[1]) if x else (None, None)
        _, a_val = tv(a); _, b_val = tv(b); _, d_val = tv(d)
        ratio_b_a = ratio_d_a = 0.0
        if a_val and abs(a_val) > 1e-9:
            ratio_b_a = (b_val or 0.0) / a_val
            ratio_d_a = (d_val or 0.0) / a_val
        results.append({"hr": hr_seg, "a_val": a_val, "b_val": b_val, "d_val": d_val,
                        "ratio_b_a": ratio_b_a, "ratio_d_a": ratio_d_a})
    return results

# ==============================================================
# 瞬き・視線
# ==============================================================

class BlinkStateMachine:
    def __init__(self, calib_sec=3.0, min_samples=30, k_close=2.0, k_open=1.2,
                 min_close_frames=1, max_close_frames=18, smooth_alpha=0.45,
                 fast_alpha=0.85, fast_margin_ratio=0.15, adapt_alpha=0.03,
                 init_close_th=0.33, init_open_th=0.35):
        self.calib_sec = float(calib_sec)
        self.min_samples = int(min_samples)
        self.k_close = float(k_close)
        self.k_open = float(k_open)
        self.min_close_frames = min_close_frames
        self.max_close_frames = max_close_frames
        self.smooth_alpha = smooth_alpha
        # 状態遷移（CLOSED/OPEN判定）専用の、追従の速い平滑値。
        # ear_smooth（キャリブレーション・ベースライン追従用）より平滑を弱め、
        # 早いまばたきの谷がEMAで埋もれて閾値を割らない問題に対応する。
        self.fast_alpha = fast_alpha
        # ear_fastによる閉眼判定は、open/closeのしきい値帯のうちこの比率以上深く
        # 沈んだ場合のみ発火させる。視線移動（サッケード）による虹彩モデルの
        # 推定ブレ程度の浅い沈み込みでは閉眼開始とみなさないための余裕。
        self.fast_margin_ratio = fast_margin_ratio
        self.adapt_alpha = adapt_alpha
        self.init_close_th = float(init_close_th)
        self.init_open_th = float(init_open_th)

        self.state = "OPEN"
        self.close_frames = 0
        self.ear_smooth = None
        self.ear_fast = None
        self.calib_started = None
        self.calib_done = False
        self.calib_samples = []
        self.open_samples = []
        self.open_mean = None
        self.open_var = None
        self.close_th = self.init_close_th
        self.open_th = self.init_open_th
        self.calib_hint = "目を開いた状態で待ってください"
        self.guided_phase = "OPEN_HOLD"
        self.temp_open_std = None
        self.temp_close_th = None
        self.temp_open_th = None
        self.slow_close_frames = 0
        self.slow_close_min = None
        self.closed_min = None
        self.blink_gap = None

    def _adapt_open_level(self, ear_value, alpha=None):
        if self.open_mean is None or self.open_var is None:
            return
        alpha = self.adapt_alpha if alpha is None else float(alpha)
        delta = ear_value - self.open_mean
        self.open_mean = (1 - alpha) * self.open_mean + alpha * ear_value
        self.open_var = (1 - alpha) * self.open_var + alpha * (delta * delta)
        self._refresh_thresholds()

    def _robust_mean_std(self, arr):
        x = np.array(arr, dtype=np.float32)
        if x.size == 0:
            return None, None
        lo, hi = np.percentile(x, [10, 90])
        x = x[(x >= lo) & (x <= hi)]
        if x.size == 0:
            return None, None
        mean = float(np.mean(x))
        std = float(np.std(x))
        return mean, max(std, 1e-3)

    def _refresh_thresholds(self):
        if self.open_mean is None or self.open_var is None:
            return
        if self.blink_gap is not None:
            gap = max(self.blink_gap, 0.03)
            self.close_th = self.open_mean - 0.40 * gap
            self.open_th = self.open_mean - 0.22 * gap
        else:
            std = math.sqrt(max(self.open_var, 1e-6))
            self.close_th = self.open_mean - max(self.k_close * std, 0.025)
            self.open_th = self.open_mean - max(self.k_open * std, 0.015)
        if self.open_th <= self.close_th + 1e-4:
            self.open_th = self.close_th + 1e-4

    def update(self, ear_now, now=None):
        if ear_now is None:
            return False, self.state, self.ear_smooth, self.calib_done, self.calib_hint
        ear_now = float(ear_now)
        now = time.time() if now is None else float(now)
        self.ear_smooth = ear_now if self.ear_smooth is None else \
            (1 - self.smooth_alpha) * self.ear_smooth + self.smooth_alpha * ear_now
        self.ear_fast = ear_now if self.ear_fast is None else \
            (1 - self.fast_alpha) * self.ear_fast + self.fast_alpha * ear_now

        if self.calib_started is None:
            self.calib_started = now
        if not self.calib_done:
            elapsed = now - self.calib_started
            self.calib_samples.append(self.ear_smooth)

            if self.guided_phase == "OPEN_HOLD":
                self.open_samples.append(self.ear_smooth)
                remain = max(0.0, self.calib_sec - elapsed)
                self.calib_hint = f"目を開いた状態で待つ {remain:.1f}s"
                if elapsed >= self.calib_sec and len(self.open_samples) >= self.min_samples:
                    mean, std = self._robust_mean_std(self.open_samples)
                    if mean is not None and std is not None:
                        self.open_mean = mean
                        self.temp_open_std = std
                        self.open_var = std * std
                        self.temp_close_th = self.open_mean - max(1.0 * std, 0.02)
                        self.temp_open_th = self.open_mean - max(0.5 * std, 0.01)
                        self.guided_phase = "SLOW_BLINK"
                        self.slow_close_frames = 0
                        self.slow_close_min = None
                        self.calib_hint = "ゆっくり1回閉じて開いてください"
                return False, self.state, self.ear_smooth, self.calib_done, self.calib_hint

            if self.guided_phase == "SLOW_BLINK":
                self.calib_hint = "ゆっくり1回閉じて開いてください"
                if self.ear_smooth < self.temp_close_th:
                    self.slow_close_frames += 1
                    self.slow_close_min = self.ear_smooth if self.slow_close_min is None else \
                        min(self.slow_close_min, self.ear_smooth)
                elif self.slow_close_frames > 0 and self.ear_smooth > self.temp_open_th:
                    if self.slow_close_frames >= self.min_close_frames and self.slow_close_min is not None:
                        gap = max(self.open_mean - self.slow_close_min, 0.02)
                        self.closed_min = self.slow_close_min
                        self.blink_gap = gap
                        self._refresh_thresholds()
                        self.calib_done = True
                        self.state = "OPEN"
                        self.close_frames = 0
                        self.calib_hint = "校正完了"
                    self.slow_close_frames = 0
                    self.slow_close_min = None

                # ガイド校正が長引いた場合は自動しきい値へフォールバック
                if not self.calib_done and elapsed >= 12.0 and self.open_mean is not None:
                    self._refresh_thresholds()
                    self.calib_done = True
                    self.calib_hint = "校正完了(自動)"

                return False, self.state, self.ear_smooth, self.calib_done, self.calib_hint

        blink_event = False
        if self.state == "OPEN":
            # 早いまばたきはear_smoothだけでは谷が浅くなり閾値を割らないことがあるため、
            # 追従の速いear_fastも使う。ただし視線移動（サッケード）でも虹彩モデルの
            # 推定がわずかに揺れてear_fastが下がることがあるため、ear_fast側は
            # open/close帯をfast_margin_ratio以上深く沈んだ時だけ閉眼開始とみなし、
            # 浅い揺れは無視する。
            band = max(self.open_th - self.close_th, 1e-3)
            fast_close_th = self.close_th - self.fast_margin_ratio * band
            if self.ear_fast < fast_close_th or self.ear_smooth < self.close_th:
                self.state = "CLOSED"
                self.close_frames = 1
            else:
                if self.open_mean is not None and self.ear_smooth > self.open_th:
                    self._adapt_open_level(self.ear_smooth)
        else:
            self.close_frames += 1
            if self.ear_fast > self.open_th or self.ear_smooth > self.open_th:
                if self.min_close_frames <= self.close_frames <= self.max_close_frames:
                    blink_event = True
                self.state = "OPEN"
                self.close_frames = 0
            elif self.close_frames > self.max_close_frames:
                self._adapt_open_level(self.ear_smooth, alpha=0.08)
                self.state = "OPEN"
                self.close_frames = 0
        self.calib_hint = "校正完了"
        return blink_event, self.state, self.ear_fast, self.calib_done, self.calib_hint

def compute_eye_metrics(eye_contour, iris, prev_gaze):
    if eye_contour is None or len(eye_contour) == 0: return None,None,None,None,None
    pts = eye_contour[:,:2]; xs,ys = pts[:,0],pts[:,1]
    eye_width = float(xs.max()-xs.min())
    if eye_width <= 1e-6: return None,None,None,None,None
    eye_center = np.array([(xs.max()+xs.min())/2,(ys.max()+ys.min())/2], dtype=np.float32)
    upper=pts[ys<eye_center[1]]; lower=pts[ys>=eye_center[1]]
    if len(upper)==0 or len(lower)==0: return None,None,None,eye_center,eye_width
    ear_now = (float(lower[:,1].mean())-float(upper[:,1].mean()))/eye_width
    if iris is None or len(iris)==0: return ear_now,None,None,eye_center,eye_width
    gaze = (iris[:,:2].mean(axis=0)-eye_center)/eye_width
    speed = float(np.linalg.norm(gaze-prev_gaze)) if prev_gaze is not None else 0.0
    return ear_now, gaze, speed, eye_center, eye_width

def get_face_center_xy(det, frame_shape):
    h, w = frame_shape[:2]
    # FaceLandmarksDetector は (N,3) の ndarray を返す
    if isinstance(det, np.ndarray) and det.ndim==2 and det.shape[1]>=2:
        xs,ys = det[:,0].astype(np.float32), det[:,1].astype(np.float32)
        if xs.max() <= 1.0: xs *= w
        if ys.max() <= 1.0: ys *= h
        return int(xs.mean()), int(ys.mean())
    return w//2, h//2


def compute_face_area_ratio(det, frame_shape):
    h, w = frame_shape[:2]
    if not isinstance(det, np.ndarray) or det.ndim != 2 or det.shape[1] < 2:
        return None
    xs, ys = det[:, 0].astype(np.float32), det[:, 1].astype(np.float32)
    if xs.max() <= 1.0:
        xs *= w
    if ys.max() <= 1.0:
        ys *= h
    face_w = float(xs.max() - xs.min())
    face_h = float(ys.max() - ys.min())
    if face_w <= 1e-6 or face_h <= 1e-6 or w <= 0 or h <= 0:
        return None
    return (face_w * face_h) / float(w * h)

def compute_face_xy(cx, cy, w, h):
    return (cx-w/2)/(w/2), (cy-h/2)/(h/2)

def compute_blink_rate_per_min(blink_timestamps, window_sec=60.0):
    return len(blink_timestamps)*(60.0/window_sec) if window_sec>0 else 0.0


# 顔/虹彩検出が失敗した際に無言で握りつぶさず、頻度を抑えつつ可視化するためのログ。
# 俯き・速いまばたきなど難しい姿勢で検出自体が失敗しているのか、
# 閾値側の問題なのかを切り分けられるようにする。
_err_log_last = {}

def log_rate_limited(key, exc, interval=5.0, full_traceback=False):
    now = time.time()
    last = _err_log_last.get(key, 0.0)
    if now - last < interval:
        return
    _err_log_last[key] = now
    if full_traceback:
        import traceback
        print(f"[warn] {key} failed (showing at most once every {interval:.0f}s):")
        traceback.print_exc()
    else:
        print(f"[warn] {key} failed (showing at most once every {interval:.0f}s): {exc!r}")


def format_duration_mmss(total_seconds):
    total_seconds = max(0, int(total_seconds))
    minutes = total_seconds // 60
    seconds = total_seconds % 60
    return f"{minutes:02d}:{seconds:02d}"

# ==============================================================
# GAS 送信
# ==============================================================

def send_to_gas_async(payload):
    if GAS_SHARED_SECRET:
        payload = {**payload, "token": GAS_SHARED_SECRET}
    def _send():
        try: requests.post(GAS_URL, json=payload, timeout=10, allow_redirects=True)
        except Exception as e: print("POST error:", e)
    threading.Thread(target=_send, daemon=True).start()


def send_break_notification_async(title, message):
    script = f'display notification "{message}" with title "{title}" sound name "Glass"'
    def _send():
        try:
            subprocess.run(["osascript", "-e", script], check=False)
        except Exception as e:
            print("Notification error:", e)
    threading.Thread(target=_send, daemon=True).start()

# ==============================================================
# メインウィンドウ
# ==============================================================

class IntegratedMonitorWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("統合ヘルスモニター")
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1280, screen.width()), min(820, screen.height()-40))
        self._apply_stylesheet()

        self.cap = None
        self.face_recorder = None
        self._face_frame = {}

        # VPG
        self.face_cascade = cv2.CascadeClassifier(
            cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        self.vpg_roi=None; self.last_roi_update=0
        self.time_buf=[]; self.g_buf=[]; self.max_buffer_sec=6.0
        self.coef=dict(alpha=18.0,beta=-12.0,gamma=0.25,delta=10.0,epsilon=-6.0,zeta=0.15)
        self.is_calibrated=False
        self.base_rb=0.0; self.base_rd=0.0; self.base_hr=60.0
        self.base_sbp0=115.0; self.base_dbp0=75.0
        self.batch_hr=[]; self.batch_sys=[]; self.batch_dia=[]; self.batch_size=10
        self._last_t_rel=None; self._last_g2=None
        self._last_hr=None; self._last_rb=0.0; self._last_rd=0.0
        self.latest_hr=None; self.latest_sbp=None; self.latest_dbp=None

        # 虹彩
        if IRIS_OK:
            self.face_lm_detector=FaceLandmarksDetector()
            self.iris_detector=IrisDetector()
        else:
            self.face_lm_detector=None; self.iris_detector=None
        self.left_blinker=BlinkStateMachine(); self.right_blinker=BlinkStateMachine()
        self.prev_left_gaze=None; self.prev_right_gaze=None
        self.blink_total=0; self.blink_times=deque()
        self._last_blink_event_time=None
        self.faceX=None; self.faceY=None; self.distFromCenter=None
        self.face_area_ratio=None
        self.drowsy_flags=deque()
        self.latest_drowsy_ratio=0.0
        self.absence_count=0
        self.absence_start_time=None
        self.absence_active=False
        self.total_absence_sec=0.0
        self.session_start_time=None
        self.seated_percentage=100.0
        self.focused_time_sec=0.0
        self.last_focus_eval_time=None
        self.not_focused_since=None
        self.last_break_notification_time=None
        self.face_too_close_since=None
        self.last_face_close_notification_time=None
        self.posture_warning_active=False
        self.yaw_hist=deque(maxlen=SMOOTHING_WINDOW)
        self.pitch_hist=deque(maxlen=SMOOTHING_WINDOW)
        self.roll_hist=deque(maxlen=SMOOTHING_WINDOW)
        self.gaze_x_hist=deque(maxlen=SMOOTHING_WINDOW)
        self.gaze_y_hist=deque(maxlen=SMOOTHING_WINDOW)
        self.score_ear_hist=deque(maxlen=SMOOTHING_WINDOW)
        self.latest_concentration_score=None
        self.subject_id="unknown"

        self._init_ui()

        self.frame_timer=QTimer(); self.frame_timer.setInterval(33)
        self.frame_timer.timeout.connect(self._on_frame)
        self.analysis_timer=QTimer(); self.analysis_timer.setInterval(1000)
        self.analysis_timer.timeout.connect(self._run_vpg_analysis)
        self.gas_timer=QTimer(); self.gas_timer.setInterval(SEND_INTERVAL*1000)
        self.gas_timer.timeout.connect(self._send_gas)

    def _apply_stylesheet(self):
        self.setStyleSheet("""
            QWidget { background:#F0F2F5; font-family:"Segoe UI",sans-serif; color:#222; }
            QFrame#card { background:#FFF; border-radius:8px; border:1px solid #DDD; }
            QPushButton { border:1px solid #CCC; padding:6px 14px;
                          border-radius:6px; font-weight:bold; background:#FFF; }
            QPushButton#btn_start { background:#F5A623; color:white; border:none; font-size:14px; }
            QPushButton#btn_stop  { background:#E53935; color:white; border:none; font-size:14px; }
            QPushButton#btn_calib { background:#4CAF50; color:white; border:none; }
            QGroupBox { font-weight:bold; border:1px solid #CCC; border-radius:6px;
                        margin-top:8px; padding-top:4px; }
            QGroupBox::title { subcontrol-origin:margin; subcontrol-position:top left;
                               padding:0 6px; left:10px; }
            QTabBar::tab { padding:6px 16px; font-weight:bold; }
            QTabBar::tab:selected { background:#F5A623; color:white; border-radius:4px 4px 0 0; }
            QLineEdit { border:1px solid #CCC; border-radius:4px; padding:4px; }
        """)

    # ----------------------------------------------------------
    # UI 構築
    # ----------------------------------------------------------
    def _init_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        # ===== 上段: タイトル + ID + ボタン + ステータス =====
        top = QHBoxLayout(); top.setSpacing(8)
        top.addWidget(QLabel("✚ 統合ヘルスモニター",
            styleSheet="font-size:16px;font-weight:bold;color:#2C3E50;"))
        top.addWidget(QLabel("被験者ID:", styleSheet="font-weight:bold;font-size:13px;"))
        self.edit_subject = QLineEdit()
        self.edit_subject.setPlaceholderText("subject_01")
        self.edit_subject.setFixedWidth(120)
        top.addWidget(self.edit_subject)
        top.addStretch()

        self.btn_start = QPushButton("▶ 計測開始", objectName="btn_start")
        self.btn_start.setFixedHeight(34); self.btn_start.clicked.connect(self.start_monitor)
        self.btn_stop  = QPushButton("■ 停止",    objectName="btn_stop")
        self.btn_stop.setFixedHeight(34); self.btn_stop.clicked.connect(self.stop_monitor)
        self.btn_stop.setEnabled(False)
        self.btn_calib = QPushButton("🎯 VPG校正", objectName="btn_calib")
        self.btn_calib.setFixedHeight(34); self.btn_calib.clicked.connect(self.calibrate_baseline)
        self.btn_calib.setEnabled(False)
        top.addWidget(self.btn_start); top.addWidget(self.btn_stop); top.addWidget(self.btn_calib)

        self.status_label = QLabel("待機中")
        self.status_label.setStyleSheet(
            "color:#555;background:#E0E0E0;padding:4px 8px;border-radius:4px;font-size:12px;")
        self.status_label.setFixedWidth(220)
        top.addWidget(self.status_label)
        root.addLayout(top)

        # 起動直後から見える瞬き校正ガイド
        self.label_blink_banner = QLabel("瞬き校正: 計測開始でガイドが始まります")
        self.label_blink_banner.setStyleSheet(
            "color:#7A4B00;background:#FFF3CD;border:2px solid #F7D27A;"
            "border-radius:6px;padding:6px 10px;font-size:14px;font-weight:bold;"
        )
        root.addWidget(self.label_blink_banner)

        # ===== 中段: 左列(カメラ上 / 脈波下) + 右列(指標) =====
        mid = QHBoxLayout(); mid.setSpacing(8)

        left = QVBoxLayout(); left.setSpacing(6)

        # カメラ
        cam_card = QFrame(objectName="card")
        cam_vl = QVBoxLayout(cam_card); cam_vl.setContentsMargins(4,4,4,4)
        self.video_label = QLabel("カメラ未接続")
        self.video_label.setAlignment(Qt.AlignCenter)
        self.video_label.setFixedSize(460, 345)
        self.video_label.setStyleSheet("background:#CCC;color:#888;border-radius:4px;")
        cam_vl.addWidget(self.video_label)
        left.addWidget(cam_card, stretch=3)

        # 脈波グラフ（左下）
        g_card = QFrame(objectName="card")
        g_card.setFixedHeight(190)
        gl = QVBoxLayout(g_card); gl.setContentsMargins(6,4,6,6)
        gl.addWidget(QLabel("脈波リアルタイム", styleSheet="color:#888;font-size:10px;"))
        self.fig = Figure(figsize=(4, 1.6), facecolor='white')
        self.ax  = self.fig.add_subplot(111); self.ax.axis('off')
        self.canvas = FigureCanvas(self.fig)
        gl.addWidget(self.canvas)
        left.addWidget(g_card, stretch=2)

        mid.addLayout(left, stretch=4)

        # 右側
        right = QVBoxLayout(); right.setSpacing(6)

        # タブを廃止して、脈波系と瞬きを同じ画面に並べて表示
        monitor_card = QFrame(objectName="card")
        monitor_vl = QVBoxLayout(monitor_card)
        monitor_vl.setContentsMargins(8, 8, 8, 8)
        monitor_vl.setSpacing(6)
        monitor_vl.addWidget(QLabel("モニタリング指標",
            styleSheet="font-size:12px;font-weight:bold;color:#666;"))
        monitor_vl.addWidget(self._build_vpg_tab())
        divider = QFrame()
        divider.setFrameShape(QFrame.HLine)
        divider.setStyleSheet("color:#DDD;")
        monitor_vl.addWidget(divider)
        monitor_vl.addWidget(self._build_iris_tab())
        right.addWidget(monitor_card, stretch=1)

        mid.addLayout(right, stretch=5)
        root.addLayout(mid)

    # ----------------------------------------------------------
    # VPG タブ
    # ----------------------------------------------------------
    def _build_vpg_tab(self):
        w = QWidget()
        vl = QVBoxLayout(w); vl.setContentsMargins(6,6,6,6); vl.setSpacing(6)

        row1 = QHBoxLayout(); row1.setSpacing(8)
        row1.addWidget(self._metric_card("推定血圧", "label_bp", "mmHg", "#E65100"))
        row1.addWidget(self._metric_card("心拍数",   "label_hr", "bpm",  "#1565C0"))
        vl.addLayout(row1)

        sg = QGroupBox("基準値設定（校正用）")
        sgl = QHBoxLayout(); sgl.setSpacing(8)
        sgl.addWidget(QLabel("最高血圧:"))
        self.spin_sbp = QSpinBox(); self.spin_sbp.setRange(80,200); self.spin_sbp.setValue(115)
        sgl.addWidget(self.spin_sbp)
        sgl.addWidget(QLabel("最低血圧:"))
        self.spin_dbp = QSpinBox(); self.spin_dbp.setRange(40,130); self.spin_dbp.setValue(75)
        sgl.addWidget(self.spin_dbp)
        sg.setLayout(sgl)
        vl.addWidget(sg)

        self.label_params = QLabel("a:- b:- d:-", styleSheet="color:#999;font-size:11px;")
        vl.addWidget(self.label_params)
        vl.addStretch()
        return w

    # ----------------------------------------------------------
    # 虹彩タブ
    # ----------------------------------------------------------
    def _build_iris_tab(self):
        w = QWidget()
        vl = QVBoxLayout(w); vl.setContentsMargins(6,6,6,6); vl.setSpacing(6)

        row1 = QHBoxLayout(); row1.setSpacing(8)
        row1.addWidget(self._metric_card("総瞬き回数",         "label_blink_total",  "回",    "#1565C0"))
        row1.addWidget(self._metric_card(f"直近{BLINK_WINDOW_SEC}s", "label_blink_window", "回", "#1565C0"))
        vl.addLayout(row1)

        row2 = QHBoxLayout(); row2.setSpacing(8)
        row2.addWidget(self._metric_card("集中状態",  "label_focused",    "",      "#2E7D32"))
        row2.addWidget(self._metric_card("瞬き頻度",  "label_blink_rate", "回/分", "#5D4037"))
        vl.addLayout(row2)

        row2b = QHBoxLayout(); row2b.setSpacing(8)
        row2b.addWidget(self._metric_card("集中スコア", "label_concentration_score", "/100", "#00695C"))
        vl.addLayout(row2b)

        row3 = QHBoxLayout(); row3.setSpacing(8)
        row3.addWidget(self._metric_card("眠気割合", "label_drowsy_ratio", "%", "#6A1B9A"))
        row3.addWidget(self._metric_card("離席回数", "label_absence_count", "回", "#AD1457"))
        vl.addLayout(row3)

        row4 = QHBoxLayout(); row4.setSpacing(8)
        row4.addWidget(self._metric_card("離席時間", "label_absence_time", "", "#EF6C00"))
        row4.addWidget(self._metric_card("着席率",   "label_seated_rate",  "%", "#00897B"))
        vl.addLayout(row4)

        row5 = QHBoxLayout(); row5.setSpacing(8)
        row5.addWidget(self._metric_card("総計測時間", "label_total_time", "", "#3949AB"))
        row5.addWidget(self._metric_card("集中時間",   "label_focused_time", "", "#2E7D32"))
        vl.addLayout(row5)

        self.label_face_pos = QLabel("顔位置  X:-  Y:-",
            styleSheet="color:#777;font-size:12px;padding:2px 4px;")
        vl.addWidget(self.label_face_pos)
        self.label_blink_calib = QLabel(
            "瞬き校正: 未開始",
            styleSheet="color:#555;background:#FFF3CD;border:1px solid #FFE69C;"
                       "border-radius:4px;padding:4px 6px;font-size:12px;"
        )
        vl.addWidget(self.label_blink_calib)
        vl.addStretch()
        return w

    def _metric_card(self, title, attr, unit, color="#333"):
        f = QFrame(objectName="card")
        f.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        vl = QVBoxLayout(f); vl.setContentsMargins(6,5,6,5); vl.setSpacing(1)
        vl.addWidget(QLabel(title,
            styleSheet=f"font-size:11px;font-weight:bold;color:{color};"))
        lbl = QLabel("-", alignment=Qt.AlignCenter)
        lbl.setStyleSheet(f"font-size:24px;font-weight:bold;color:{color};")
        setattr(self, attr, lbl)
        vl.addWidget(lbl)
        if unit:
            vl.addWidget(QLabel(unit, alignment=Qt.AlignCenter,
                styleSheet="font-size:11px;color:#888;"))
        return f

    def _set_blink_calib_ui(self, text, done):
        if done:
            tab_style = (
                "color:#1B5E20;background:#E8F5E9;border:1px solid #A5D6A7;"
                "border-radius:4px;padding:4px 6px;font-size:12px;"
            )
            banner_style = (
                "color:#1B5E20;background:#E8F5E9;border:2px solid #A5D6A7;"
                "border-radius:6px;padding:6px 10px;font-size:14px;font-weight:bold;"
            )
        else:
            tab_style = (
                "color:#555;background:#FFF3CD;border:1px solid #FFE69C;"
                "border-radius:4px;padding:4px 6px;font-size:12px;"
            )
            banner_style = (
                "color:#7A4B00;background:#FFF3CD;border:2px solid #F7D27A;"
                "border-radius:6px;padding:6px 10px;font-size:14px;font-weight:bold;"
            )
        self.label_blink_calib.setText(text)
        self.label_blink_calib.setStyleSheet(tab_style)
        self.label_blink_banner.setText(text)
        self.label_blink_banner.setStyleSheet(banner_style)

    def _show_blink_calibration_popup(self):
        msg = QMessageBox(self)
        msg.setIcon(QMessageBox.Information)
        msg.setWindowTitle("瞬き校正のお願い")
        msg.setText("最初に瞬き校正を行います")
        msg.setInformativeText(
            "1. 3秒ほど目を開いたままにしてください\n"
            "2. その後、ゆっくり1回だけ目を閉じて開いてください"
        )
        msg.setStandardButtons(QMessageBox.Ok)
        ok_button = msg.button(QMessageBox.Ok)
        if ok_button is not None:
            ok_button.setText("開始する")
        msg.exec_()

    def _draw_blink_calib_overlay(self, display, text):
        h, w = display.shape[:2]
        x0, y0 = 12, max(96, int(h * 0.20))
        x1, y1 = w - 12, min(h - 14, y0 + 72)
        overlay = display.copy()
        cv2.rectangle(overlay, (x0, y0), (x1, y1), (25, 35, 45), -1)
        cv2.addWeighted(overlay, 0.58, display, 0.42, 0, display)
        cv2.putText(display, "BLINK CALIBRATION", (x0 + 10, y0 + 24),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.62, (255, 220, 120), 2)
        cv2.putText(display, text[:58], (x0 + 10, y0 + 52),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.58, (255, 255, 255), 2)

    def _update_session_presence_metrics(self, now):
        if self.session_start_time is None:
            self.seated_percentage = 100.0
            return
        absence_total = self._current_absence_total(now)
        elapsed = max(0.0, now - self.session_start_time)
        if elapsed <= 0:
            self.seated_percentage = 100.0
            return
        seated_sec = max(0.0, elapsed - absence_total)
        self.seated_percentage = max(0.0, min(100.0, seated_sec / elapsed * 100.0))

    def _current_absence_total(self, now):
        absence_total = self.total_absence_sec
        if self.absence_active and self.absence_start_time is not None:
            absence_total += max(0.0, now - self.absence_start_time)
        return absence_total

    def _current_session_elapsed(self, now):
        if self.session_start_time is None:
            return 0.0
        return max(0.0, now - self.session_start_time)

    def _handle_face_present(self, now):
        if self.absence_active and self.absence_start_time is not None:
            self.total_absence_sec += now - self.absence_start_time
            self.absence_active = False
            self.absence_start_time = None
        elif self.absence_start_time is not None and not self.absence_active:
            self.absence_start_time = None
        self._update_session_presence_metrics(now)

    def _handle_face_absent(self, now):
        if self.session_start_time is None:
            return
        if self.absence_start_time is None:
            self.absence_start_time = now
        elif (not self.absence_active) and (now - self.absence_start_time >= ABSENCE_THRESHOLD_SEC):
            self.absence_count += 1
            self.absence_active = True
        self._update_session_presence_metrics(now)

    def _finalize_absence_tracking(self, now):
        if self.absence_active and self.absence_start_time is not None:
            self.total_absence_sec += now - self.absence_start_time
            self.absence_active = False
            self.absence_start_time = None
        self._update_session_presence_metrics(now)

    def _update_focus_notification(self, now, is_focused, calib_ready):
        if not calib_ready:
            self.not_focused_since = None
            return
        if is_focused:
            self.not_focused_since = None
            return
        if self.not_focused_since is None:
            self.not_focused_since = now
            return
        sustained_unfocused_sec = now - self.not_focused_since
        cooldown_ok = (
            self.last_break_notification_time is None or
            now - self.last_break_notification_time >= NOT_FOCUSED_NOTIFY_COOLDOWN_SEC
        )
        if sustained_unfocused_sec >= NOT_FOCUSED_NOTIFY_DELAY_SEC and cooldown_ok:
            self.last_break_notification_time = now
            send_break_notification_async("集中モニター", "集中が下がっています。少し休憩しましょう。")

    def _update_face_close_notification(self, now, face_area_ratio, face_detected):
        if (not face_detected) or face_area_ratio is None:
            self.face_too_close_since = None
            self.posture_warning_active = False
            return
        if face_area_ratio < FACE_CLOSE_AREA_RATIO_THRESHOLD:
            self.face_too_close_since = None
            self.posture_warning_active = False
            return
        if self.face_too_close_since is None:
            self.face_too_close_since = now
            self.posture_warning_active = False
            return
        sustained_close_sec = now - self.face_too_close_since
        self.posture_warning_active = sustained_close_sec >= FACE_CLOSE_NOTIFY_DELAY_SEC
        cooldown_ok = (
            self.last_face_close_notification_time is None or
            now - self.last_face_close_notification_time >= FACE_CLOSE_NOTIFY_COOLDOWN_SEC
        )
        if sustained_close_sec >= FACE_CLOSE_NOTIFY_DELAY_SEC and cooldown_ok:
            self.last_face_close_notification_time = now
            send_break_notification_async("姿勢リマインド", "顔が近いかもしれません。少し画面から離れましょう。")

    def _update_focused_time(self, now, is_focused, calib_ready, face_detected):
        if self.last_focus_eval_time is None:
            self.last_focus_eval_time = now
            return
        delta = max(0.0, now - self.last_focus_eval_time)
        self.last_focus_eval_time = now
        if calib_ready and face_detected and is_focused:
            self.focused_time_sec += delta

    # ----------------------------------------------------------
    # 起動 / 停止
    # ----------------------------------------------------------
    def start_monitor(self):
        self.subject_id = self.edit_subject.text().strip() or "unknown"

        # カメラ自動探索 (1を優先して 1,0,2 の順に試す)
        # macOSのContinuity Camera（iPhoneを連携カメラとして使う機能）が
        # 候補に混ざっていると意図しないカメラが選ばれるため、各候補の解像度を
        # ログに出す。どのインデックスがPC側か見分けるのに使う。
        self.cap = None
        for idx in [1, 0, 2]:
            cap = cv2.VideoCapture(idx)
            if cap.isOpened():
                ret, frame = cap.read()   # 実際にフレームが取れるか確認
                if ret:
                    h, w = frame.shape[:2]
                    print(f"カメラ {idx}: 解像度 {w}x{h} で取得成功")
                    self.cap = cap
                    print(f"カメラ {idx} を使用")
                    break
                else:
                    print(f"カメラ {idx}: 開けたがフレーム取得に失敗")
            cap.release()

        if self.cap is None:
            QMessageBox.critical(self, "エラー",
                "カメラが見つかりません。\n接続を確認してください。")
            return

        # リセット
        self.time_buf.clear(); self.g_buf.clear()
        self.vpg_roi=None; self.is_calibrated=False
        self.batch_hr=[]; self.batch_sys=[]; self.batch_dia=[]
        self._last_t_rel=None; self._last_g2=None; self._last_hr=None
        self.blink_total=0; self.blink_times.clear()
        self._last_blink_event_time=None
        self.prev_left_gaze=None; self.prev_right_gaze=None
        self.left_blinker=BlinkStateMachine(); self.right_blinker=BlinkStateMachine()
        self.drowsy_flags.clear()
        self.latest_drowsy_ratio=0.0
        self.absence_count=0
        self.absence_start_time=None
        self.absence_active=False
        self.total_absence_sec=0.0
        self.session_start_time=time.time()
        self.seated_percentage=100.0
        self.focused_time_sec=0.0
        self.last_focus_eval_time=self.session_start_time
        self.not_focused_since=None
        self.last_break_notification_time=None
        self.face_too_close_since=None
        self.last_face_close_notification_time=None
        self.posture_warning_active=False
        self.yaw_hist.clear(); self.pitch_hist.clear(); self.roll_hist.clear()
        self.gaze_x_hist.clear(); self.gaze_y_hist.clear(); self.score_ear_hist.clear()
        self.latest_concentration_score=None
        self.face_area_ratio=None
        try:
            packages = {}
            for name in ("mediapipe", "numpy", "opencv-python", "torch", "torchvision"):
                try:
                    packages[name] = version(name)
                except PackageNotFoundError:
                    packages[name] = None
            self.face_recorder = FaceRawRecorder(FACE_RAW_OUTPUT_DIR, self.subject_id, {
                "application": "all3.py", "packages": packages, "iris_available": IRIS_OK,
                "camera_index": idx, "image_mirrored": False,
                "coordinate_systems": {
                    "face_model_output": "MediaPipe native normalized landmark fields; absent fields omitted",
                    "face_landmarks_image_xyz": "x*width, y*height, z*width; z is relative model depth, not meters",
                    "iris_model": "returned model coordinates in the 64x64 eye crop; right x flip already undone",
                    "iris_native_model_output": "exact network output before right-eye x correction; input_horizontally_flipped identifies the network input",
                    "iris_image": "exact postprocess output consumed by compute_eye_metrics (including its z transform)",
                    "eye_side": "left/right are existing IrisDetector region names; index mapping below is authoritative",
                    "missing": "null or empty arrays mean unavailable, never zero-filled coordinates",
                },
                "face_regions": getattr(self.face_lm_detector, "landmark_indices", {}),
                "configuration": {name: value for name, value in globals().items()
                                  if name.isupper() and isinstance(value, (int, float, bool, list, np.ndarray))},
            })
        except Exception as exc:
            self.cap.release(); self.cap = None
            QMessageBox.critical(self, "保存エラー", f"生データの保存を開始できません。\n{exc}")
            return
        print(f"顔・目の生データ保存先: {self.face_recorder.path}")
        self._set_blink_calib_ui("瞬き校正中: 1) 3秒ほど目を開いて待機", done=False)
        self._show_blink_calibration_popup()

        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.btn_calib.setEnabled(True)
        self.frame_timer.start()
        self.analysis_timer.start()
        self.gas_timer.start()
        self.status_label.setText("瞬き校正中...")

    def stop_monitor(self):
        self.frame_timer.stop(); self.analysis_timer.stop(); self.gas_timer.stop()
        self._finalize_absence_tracking(time.time())
        self._send_gas(is_final=True)
        if self.face_recorder is not None:
            recorder, self.face_recorder = self.face_recorder, None
            try:
                recorder.close()
                print(f"顔・目の生データ保存完了: {recorder.path}")
            except Exception as exc:
                QMessageBox.critical(self, "保存エラー", f"生データの保存終了時にエラーが発生しました。\n{exc}")
        self.last_focus_eval_time=None
        self.face_area_ratio=None
        self.posture_warning_active=False
        if self.cap: self.cap.release(); self.cap=None
        self.video_label.setText("停止中")
        self.btn_start.setEnabled(True); self.btn_stop.setEnabled(False)
        self.btn_calib.setEnabled(False); self.status_label.setText("停止")
        self._set_blink_calib_ui("瞬き校正: 停止中", done=False)

    def closeEvent(self, event):
        if self.cap is not None or self.face_recorder is not None:
            self.stop_monitor()
        event.accept()

    def _record_face_frame(self, timestamp, frame_shape, elapsed_sec):
        if self.face_recorder is None:
            return True
        try:
            self.face_recorder.write_frame(timestamp, frame_shape, self._face_frame, elapsed_sec)
            return True
        except Exception as exc:
            # Do not continue measuring while silently losing research data.
            self.stop_monitor()
            QMessageBox.critical(self, "保存エラー", f"生データを保存できないため計測を停止しました。\n{exc}")
            return False

    # ----------------------------------------------------------
    # フレーム取得（1台共有）
    # ----------------------------------------------------------
    def _on_frame(self):
        if self.cap is None: return
        ret, frame = self.cap.read()
        captured_at = time.time()
        elapsed = time.monotonic() - self.face_recorder.started if self.face_recorder else None
        self._face_frame = {"face_detected": False, "face_landmarks_image_xyz": [],
                            "face_model_output": None, "iris": {}, "derived": {}, "errors": []}
        if not ret:
            self._face_frame["errors"].append({"stage": "camera", "message": "frame capture failed"})
            if not self._record_face_frame(captured_at, None, elapsed):
                return
            self.status_label.setText("⚠ フレーム取得失敗"); return
        display = frame.copy()
        try:
            self._process_vpg(frame, display)
        except Exception as exc:
            self._face_frame["errors"].append({"stage": "vpg", "message": str(exc)})
            log_rate_limited("vpg", exc, full_traceback=True)
        if IRIS_OK and self.face_lm_detector:
            try:
                self._process_iris(frame, display)
            except Exception as exc:
                self._face_frame["errors"].append({"stage": "face_processing", "message": str(exc)})
                log_rate_limited("face_processing", exc, full_traceback=True)
        else:
            self._face_frame["errors"].append({"stage": "face_detector", "message": "detector unavailable"})
        self._face_frame["session_state"] = {
            "absence_count": self.absence_count,
            "absence_time_sec": self._current_absence_total(captured_at),
            "seated_percentage": self.seated_percentage,
            "focused_time_sec": self.focused_time_sec,
            "posture_warning": self.posture_warning_active,
        }
        if not self._record_face_frame(captured_at, frame.shape, elapsed):
            return
        rgb = cv2.cvtColor(display, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        qimg = QImage(rgb.data, w, h, ch*w, QImage.Format_RGB888)
        self.video_label.setPixmap(
            QPixmap.fromImage(qimg).scaled(
                self.video_label.width(), self.video_label.height(),
                Qt.KeepAspectRatio, Qt.SmoothTransformation))

    # ----------------------------------------------------------
    # VPG 処理
    # ----------------------------------------------------------
    def _process_vpg(self, frame, display):
        self._auto_update_roi(frame)
        if not self.vpg_roi: return
        x, y, w, h = self.vpg_roi
        cv2.rectangle(display,(x,y),(x+w,y+h),(76,175,80),2)
        cv2.putText(display,"ROI",(x,max(y-4,12)),cv2.FONT_HERSHEY_SIMPLEX,0.45,(76,175,80),1)
        roi_g = frame[y:y+h, x:x+w, 1]
        if roi_g.size > 0:
            self.time_buf.append(time.time()); self.g_buf.append(float(roi_g.mean()))
            while len(self.time_buf)>2 and self.time_buf[-1]-self.time_buf[0]>self.max_buffer_sec:
                self.time_buf.pop(0); self.g_buf.pop(0)
            self._update_vpg_plot()

    def _auto_update_roi(self, frame):
        if time.time()-self.last_roi_update < 0.5: return
        H, W = frame.shape[:2]
        gray = cv2.equalizeHist(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
        faces = self.face_cascade.detectMultiScale(gray,1.1,5,minSize=(80,80))
        if len(faces) > 0:
            x,y,w,h = max(faces, key=lambda r:r[2]*r[3])
            fx=x+int(w*0.70); fw=max(int(w*0.07),5)
            fy=y+int(h*0.50); fh=max(int(h*0.07),5)
            fx=max(0,min(fx,W-1)); fy=max(0,min(fy,H-1))
            fw=min(fw,W-fx); fh=min(fh,H-fy)
            if fw>0 and fh>0: self.vpg_roi=(fx,fy,fw,fh)
        elif self.vpg_roi is None:
            cx,cy=W//2,H//2; self.vpg_roi=(cx-25,cy-25,50,50)
        self.last_roi_update=time.time()

    def _update_vpg_plot(self):
        if len(self.time_buf)<10: return
        t=np.array(self.time_buf,dtype=float); g=np.array(self.g_buf,dtype=float)
        t_rel=t-t[0]; dt=np.mean(np.diff(t_rel))
        if dt<=0: return
        try:
            nyq=0.5/dt
            if nyq<=3.0: return
            b,a=signal.butter(4,[0.75/nyq,3.0/nyq],btype='band')
            g2=-signal.filtfilt(b,a,g)
        except: return
        g2n=(g2-np.mean(g2))/np.std(g2) if np.std(g2)>1e-6 else g2-np.mean(g2)
        self.ax.clear(); self.ax.plot(t_rel,g2n,color='#00897B',linewidth=1.5)
        self.ax.set_ylim(-3,3); self.ax.axis('off')
        self.canvas.draw()
        self._last_t_rel=t_rel; self._last_g2=g2

    # ----------------------------------------------------------
    # 虹彩・瞬き 処理
    # ----------------------------------------------------------
    def _process_iris(self, frame, display):
        now=time.time()
        while self.blink_times and self.blink_times[0]<now-BLINK_WINDOW_SEC:
            self.blink_times.popleft()
        try:
            detections=self.face_lm_detector.predict(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB))
        except Exception as e:
            detections=[]
            self._face_frame["errors"].append({"stage": "face_detector", "message": str(e)})
            log_rate_limited("face_lm_detector.predict", e)

        self._face_frame["face_landmarks_image_xyz"] = detections
        self._face_frame["face_model_output"] = getattr(self.face_lm_detector, "last_result", None)
        self._face_frame["face_detected"] = bool(detections)
        features = self._face_frame["derived"]
        blink_3min=len(self.blink_times)
        rate=compute_blink_rate_per_min(list(self.blink_times),BLINK_WINDOW_SEC)
        is_focused=blink_3min<BLINK_FALSE_THRESHOLD
        absence_total = self._current_absence_total(now)
        session_elapsed = self._current_session_elapsed(now)

        calib_ready = self.left_blinker.calib_done and self.right_blinker.calib_done
        face_detected = bool(detections and len(detections)>0)
        if face_detected:
            self._handle_face_present(now)
            det=detections[0]
            h,w=frame.shape[:2]
            cx,cy=get_face_center_xy(det,frame.shape)
            self.faceX,self.faceY=compute_face_xy(cx,cy,w,h)
            self.distFromCenter=math.sqrt(self.faceX**2+self.faceY**2)
            self.face_area_ratio=compute_face_area_ratio(det, frame.shape)
            l_calib = self.left_blinker.calib_done
            r_calib = self.right_blinker.calib_done
            l_hint = self.left_blinker.calib_hint
            r_hint = self.right_blinker.calib_hint
            try:
                le_img,re_img,lc,rc=self.iris_detector.preprocess(frame,det)
                iris = self._face_frame["iris"]
                iris["left"] = {"crop_center_xyz": lc[0], "crop_scale": lc[1], "patch_size": self.iris_detector.patch_size}
                iris["right"] = {"crop_center_xyz": rc[0], "crop_scale": rc[1], "patch_size": self.iris_detector.patch_size}
                le_c,le_i=self.iris_detector.predict(le_img)
                iris["left"]["native_model_output"] = getattr(self.iris_detector, "last_model_output", None)
                iris["left"].update(model_contour_xyz=le_c, model_iris_xyz=le_i)
                re_c,re_i=self.iris_detector.predict(re_img,isLeft=False)
                iris["right"]["native_model_output"] = getattr(self.iris_detector, "last_model_output", None)
                iris["right"].update(model_contour_xyz=re_c, model_iris_xyz=re_i)
                ol_c,ol_i=self.iris_detector.postprocess(le_c,le_i,lc)
                iris["left"].update(image_contour_xyz=ol_c, image_iris_xyz=ol_i)
                or_c,or_i=self.iris_detector.postprocess(re_c,re_i,rc)
                iris["right"].update(image_contour_xyz=or_c, image_iris_xyz=or_i)
                le_ear,lg,lspeed,lct,lw=compute_eye_metrics(ol_c,ol_i,self.prev_left_gaze)
                lb_ev, _, _, l_calib, l_hint = self.left_blinker.update(le_ear, now=now); self.prev_left_gaze=lg
                re_ear,rg,rspeed,rct,rw=compute_eye_metrics(or_c,or_i,self.prev_right_gaze)
                rb_ev, _, _, r_calib, r_hint = self.right_blinker.update(re_ear, now=now); self.prev_right_gaze=rg
                features["eyes"] = {
                    "left": {"ear": le_ear, "gaze_xy": lg, "gaze_speed_per_frame": lspeed,
                             "center_xy": lct, "width_px": lw, "blink_event": lb_ev},
                    "right": {"ear": re_ear, "gaze_xy": rg, "gaze_speed_per_frame": rspeed,
                              "center_xy": rct, "width_px": rw, "blink_event": rb_ev},
                }
                ear_values = [ear for ear in (le_ear, re_ear) if ear is not None]
                if ear_values:
                    avg_ear = float(np.mean(ear_values))
                    drowsy_flag = 1 if avg_ear < EAR_DROWSY_THRESHOLD else 0
                    self.drowsy_flags.append((now, drowsy_flag))
                while self.drowsy_flags and self.drowsy_flags[0][0] < now - DROWSY_WINDOW_SEC:
                    self.drowsy_flags.popleft()
                if self.drowsy_flags:
                    self.latest_drowsy_ratio = float(np.mean([flag for _, flag in self.drowsy_flags]))
                else:
                    self.latest_drowsy_ratio = 0.0
                can_count_blink = (
                    self._last_blink_event_time is None or
                    now - self._last_blink_event_time >= 0.25
                )
                if (l_calib and r_calib) and (lb_ev or rb_ev) and can_count_blink:
                    self._last_blink_event_time = now
                    self.blink_total+=1; self.blink_times.append(now); blink_3min+=1
                    cv2.rectangle(display,(0,0),(display.shape[1],display.shape[0]),(0,0,255),8)
                for pt in [*ol_i,*or_i]: cv2.circle(display,tuple(pt[:2].astype(int)),1,(0,255,0),-1)
                for pt in [*ol_c,*or_c]: cv2.circle(display,tuple(pt[:2].astype(int)),1,(255,0,0),-1)
                if lg is not None and lct is not None and lw:
                    cv2.arrowedLine(display,tuple(lct.astype(int)),
                        tuple((lct+lg*lw).astype(int)),(0,255,0),2,tipLength=0.3)
                if rg is not None and rct is not None and rw:
                    cv2.arrowedLine(display,tuple(rct.astype(int)),
                        tuple((rct+rg*rw).astype(int)),(255,0,255),2,tipLength=0.3)
            except Exception as e:
                self._face_frame["errors"].append({"stage": "iris", "message": str(e)})
                log_rate_limited("iris_blink_processing", e, full_traceback=True)

            # ---- 集中スコアリング（頭の向き・視線・眠気・EAR・瞬き頻度を統合） ----
            pose = get_head_pose_from_det(det, w, h)
            features["head_pose"] = pose
            if pose is not None:
                self.yaw_hist.append(pose["yaw"])
                self.pitch_hist.append(pose["pitch"])
                self.roll_hist.append(pose["roll"])
                try:
                    l_iris_center = det[LEFT_IRIS][:, :2].astype(np.float64).mean(axis=0)
                    r_iris_center = det[RIGHT_IRIS][:, :2].astype(np.float64).mean(axis=0)
                    l_gx, l_gy = normalize_gaze_point(
                        l_iris_center, _lm(det, LEFT_EYE_OUTER), _lm(det, LEFT_EYE_INNER),
                        _lm(det, LEFT_EYE_UP), _lm(det, LEFT_EYE_DOWN)
                    )
                    r_gx, r_gy = normalize_gaze_point(
                        r_iris_center, _lm(det, RIGHT_EYE_OUTER), _lm(det, RIGHT_EYE_INNER),
                        _lm(det, RIGHT_EYE_UP), _lm(det, RIGHT_EYE_DOWN)
                    )
                    self.gaze_x_hist.append((l_gx + (1.0 - r_gx)) / 2.0)
                    self.gaze_y_hist.append((l_gy + r_gy) / 2.0)
                    mesh_ear = (
                        eye_aspect_ratio_from_det(det, LEFT_EYE_OUTER, LEFT_EYE_INNER, LEFT_EYE_UP, LEFT_EYE_DOWN) +
                        eye_aspect_ratio_from_det(det, RIGHT_EYE_OUTER, RIGHT_EYE_INNER, RIGHT_EYE_UP, RIGHT_EYE_DOWN)
                    ) / 2.0
                    self.score_ear_hist.append(mesh_ear)
                    features["mesh_eye_metrics"] = {"left_gaze_xy": [l_gx, l_gy],
                                                    "right_gaze_xy": [r_gx, r_gy], "ear_mean": mesh_ear}
                except Exception as exc:
                    self._face_frame["errors"].append({"stage": "mesh_eye_metrics", "message": str(exc)})

                if self.gaze_x_hist and self.score_ear_hist:
                    score_inputs = dict(
                        yaw=float(np.mean(self.yaw_hist)),
                        pitch=float(np.mean(self.pitch_hist)),
                        roll=float(np.mean(self.roll_hist)),
                        gaze_x=float(np.mean(self.gaze_x_hist)),
                        gaze_y=float(np.mean(self.gaze_y_hist)),
                        ear=float(np.mean(self.score_ear_hist)),
                        blink_rate_per_min=rate,
                        yaw_std=float(np.std(self.yaw_hist)) if len(self.yaw_hist) >= 2 else 0.0,
                        pitch_std=float(np.std(self.pitch_hist)) if len(self.pitch_hist) >= 2 else 0.0,
                        gaze_x_std=float(np.std(self.gaze_x_hist)) if len(self.gaze_x_hist) >= 2 else 0.0,
                        gaze_y_std=float(np.std(self.gaze_y_hist)) if len(self.gaze_y_hist) >= 2 else 0.0,
                        drowsy_ratio=self.latest_drowsy_ratio,
                    )
                    features["score_inputs"] = score_inputs
                    self.latest_concentration_score = compute_concentration_score(**score_inputs)
                    features["concentration_score"] = self.latest_concentration_score
                    is_focused = self.latest_concentration_score >= CONCENTRATION_FOCUS_THRESHOLD

            if not (l_calib and r_calib):
                guide_text = l_hint if not l_calib else r_hint
                self._draw_blink_calib_overlay(
                    display,
                    f"1) 3秒開眼で待機  2) ゆっくり1回閉眼/開眼  |  {guide_text}"
                )
            calib_ready = l_calib and r_calib
            if calib_ready:
                self._set_blink_calib_ui("瞬き校正: 完了（通常の瞬き検出中）", done=True)
            else:
                guide_text = l_hint if not l_calib else r_hint
                self._set_blink_calib_ui(
                    "瞬き校正中: 1)3秒開眼で待機 → 2)ゆっくり1回閉眼/開眼  |  " + guide_text,
                    done=False
                )
        else:
            self.face_area_ratio=None
            self.latest_concentration_score=None
            self._handle_face_absent(now)
            if not calib_ready:
                self._set_blink_calib_ui("瞬き校正中: 顔をカメラ中央に合わせてください", done=False)
                self._draw_blink_calib_overlay(
                    display,
                    "顔をカメラ中央に合わせてください"
                )

        features.update({
            "face_position": {"x": self.faceX, "y": self.faceY, "distance_from_center": self.distFromCenter,
                              "area_ratio": self.face_area_ratio} if face_detected else None,
            "blink_total": self.blink_total,
            "blink_rate_per_min": compute_blink_rate_per_min(list(self.blink_times), BLINK_WINDOW_SEC),
            "blink_calibration_ready": calib_ready,
            "is_focused": is_focused if calib_ready and face_detected else None,
            "drowsy_ratio": self.latest_drowsy_ratio if face_detected and "eyes" in features else None,
            "left_blink_state": vars(self.left_blinker), "right_blink_state": vars(self.right_blinker),
        })
        self._update_focused_time(now, is_focused, calib_ready, face_detected)

        if calib_ready:
            if self.status_label.text().startswith("瞬き校正中"):
                self.status_label.setText("計測中...")
        else:
            self.status_label.setText("瞬き校正中...")

        self._update_focus_notification(now, is_focused, calib_ready)
        self._update_face_close_notification(now, self.face_area_ratio, face_detected)

        cv2.putText(display,f"Blinks:{self.blink_total}({blink_3min}/{BLINK_WINDOW_SEC}s)",
                    (10,28),cv2.FONT_HERSHEY_SIMPLEX,0.6,(255,255,0),2)
        score_text = "-" if self.latest_concentration_score is None else str(self.latest_concentration_score)
        cv2.putText(display,f"Focus:{'YES' if is_focused else 'NO'} Score:{score_text} {rate:.1f}/min",
                    (10,54),cv2.FONT_HERSHEY_SIMPLEX,0.6,(0,255,0) if is_focused else (0,0,255),2)
        if self.latest_hr:
            cv2.putText(display,f"HR:{self.latest_hr} BP:{self.latest_sbp}/{self.latest_dbp}",
                        (10,80),cv2.FONT_HERSHEY_SIMPLEX,0.6,(0,200,255),2)
        cv2.putText(display, f"Drowsy:{self.latest_drowsy_ratio*100:.0f}% Seat:{self.seated_percentage:.0f}%",
                    (10,106), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (180, 120, 255), 2)
        cv2.putText(display, f"Absent:{self.absence_count} Time:{format_duration_mmss(absence_total)}",
                    (10,132), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 140, 255), 2)

        self.label_blink_total.setText(str(self.blink_total))
        self.label_blink_window.setText(str(blink_3min))
        self.label_blink_rate.setText(f"{rate:.1f}")
        fc="#2E7D32" if is_focused else "#E53935"
        self.label_focused.setText("集中しています" if is_focused else "集中できていません")
        self.label_focused.setStyleSheet(f"font-size:22px;font-weight:bold;color:{fc};")
        self.label_concentration_score.setText(
            "-" if self.latest_concentration_score is None else str(self.latest_concentration_score)
        )
        self.label_drowsy_ratio.setText(f"{self.latest_drowsy_ratio*100:.0f}")
        self.label_absence_count.setText(str(self.absence_count))
        self.label_absence_time.setText(format_duration_mmss(absence_total))
        self.label_seated_rate.setText(f"{self.seated_percentage:.0f}")
        self.label_total_time.setText(format_duration_mmss(session_elapsed))
        self.label_focused_time.setText(format_duration_mmss(self.focused_time_sec))
        if self.faceX is not None:
            self.label_face_pos.setText(f"顔位置  X:{self.faceX:+.3f}  Y:{self.faceY:+.3f}")

    # ----------------------------------------------------------
    # VPG 解析（1秒毎）
    # ----------------------------------------------------------
    def _run_vpg_analysis(self):
        if self._last_t_rel is None: return
        fft_hr=self._calc_hr_fft(self._last_t_rel,self._last_g2)
        if fft_hr is None: return
        current_hr=int(fft_hr)
        results=compute_all_cycles_features(self._last_t_rel,self._last_g2)
        if not results: return
        seg=results[-1]
        a,b,d=seg["a_val"],seg["b_val"],seg["d_val"]
        rb,rd=seg["ratio_b_a"],seg["ratio_d_a"]
        self._last_hr=current_hr; self._last_rb=rb; self._last_rd=rd
        base_rb=self.base_rb if self.is_calibrated else rb
        base_rd=self.base_rd if self.is_calibrated else rd
        base_hr=self.base_hr if self.is_calibrated else current_hr
        drb,drd,dhr=rb-base_rb,rd-base_rd,current_hr-base_hr
        c=self.coef
        est_sys=self.base_sbp0+c["alpha"]*drb+c["beta"]*drd+c["gamma"]*dhr
        est_dia=self.base_dbp0+c["delta"]*drb+c["epsilon"]*drd+c["zeta"]*dhr
        if not(50<est_sys<250) or not(30<est_dia<150) or est_sys<=est_dia+10: return
        self.batch_hr.append(current_hr); self.batch_sys.append(est_sys); self.batch_dia.append(est_dia)
        blink_calib_ready = self.left_blinker.calib_done and self.right_blinker.calib_done
        if blink_calib_ready:
            if self.is_calibrated:
                self.status_label.setText(f"VPG測定中({len(self.batch_hr)}/{self.batch_size})")
            else:
                self.status_label.setText("🎯 VPG校正ボタンを押してください")
        if len(self.batch_hr)>=self.batch_size:
            def tm(data):
                if len(data)<=2: return sum(data)/len(data)
                s=sorted(data); return sum(s[1:-1])/(len(s)-2)
            avg_hr=int(tm(self.batch_hr)); avg_sys=int(tm(self.batch_sys)); avg_dia=int(tm(self.batch_dia))
            self.latest_hr=avg_hr; self.latest_sbp=avg_sys; self.latest_dbp=avg_dia
            self.label_bp.setText(f"{avg_sys}/{avg_dia}")
            self.label_hr.setText(str(avg_hr))
            clr="#E53935" if avg_sys>140 else "#E65100"
            self.label_bp.setStyleSheet(f"font-size:28px;font-weight:bold;color:{clr};")
            self.batch_hr=[]; self.batch_sys=[]; self.batch_dia=[]
            if blink_calib_ready:
                self.status_label.setText("✅ VPG測定完了")
        va=a or 0.0; vb=b or 0.0; vd=d or 0.0
        self.label_params.setText(f"a:{va:.3f}  b:{vb:.3f}  d:{vd:.3f}")

    def _calc_hr_fft(self,t,g):
        if len(t)<30: return None
        t_uni=np.linspace(t[0],t[-1],len(t))
        g_uni=np.interp(t_uni,t,g)
        g_w=(g_uni-np.mean(g_uni))*np.hanning(len(t_uni))
        fft_r=np.fft.rfft(g_w); freqs=np.fft.rfftfreq(len(g_w),d=(t_uni[1]-t_uni[0]))
        power=np.abs(fft_r)**2; mask=(freqs>=45/60)&(freqs<=200/60)
        if not mask.any(): return None
        return freqs[mask][np.argmax(power[mask])]*60.0

    # ----------------------------------------------------------
    # 校正
    # ----------------------------------------------------------
    def calibrate_baseline(self):
        if self._last_hr is None:
            QMessageBox.warning(self,"待機","データ不足。しばらく待ってください。"); return
        self.base_sbp0=float(self.spin_sbp.value()); self.base_dbp0=float(self.spin_dbp.value())
        self.base_hr=self._last_hr; self.base_rb=self._last_rb; self.base_rd=self._last_rd
        self.is_calibrated=True
        self.btn_calib.setText("✅ 校正済み")
        self.btn_calib.setStyleSheet("background:#999;color:#FFF;border:none;")
        QMessageBox.information(self,"校正完了",
            f"SBP:{int(self.base_sbp0)}  DBP:{int(self.base_dbp0)}  HR:{self.base_hr}")

    # ----------------------------------------------------------
    # GAS 送信
    # ----------------------------------------------------------
    def _send_gas(self, is_final=False):
        now = time.time()
        absence_total = self._current_absence_total(now)
        session_elapsed = self._current_session_elapsed(now)
        self._update_session_presence_metrics(now)
        ts=time.strftime("%Y-%m-%d %H:%M:%S")
        blink_3min=len(self.blink_times)
        rate=compute_blink_rate_per_min(list(self.blink_times),BLINK_WINDOW_SEC)
        if self.latest_concentration_score is not None:
            is_focused = self.latest_concentration_score >= CONCENTRATION_FOCUS_THRESHOLD
        else:
            is_focused = blink_3min<BLINK_FALSE_THRESHOLD
        blink_calib_ready = self.left_blinker.calib_done and self.right_blinker.calib_done
        send_to_gas_async({"sheet":"FocusStatus","timestamp":ts,
            "isFocused":is_focused,"subjectId":self.subject_id})
        send_to_gas_async({"sheet":"Face","timestamp":ts,"subjectId":self.subject_id,
            "isFocused":is_focused,"blinkTotal":self.blink_total,"blinkRatePerMin":rate,
            "faceX":self.faceX,"faceY":self.faceY,"distFromCenter":self.distFromCenter,
            "faceAreaRatio":self.face_area_ratio,"postureWarning":self.posture_warning_active,
            "blinkCalibrationReady":blink_calib_ready,"isFinal":is_final,
            "drowsyRatio":self.latest_drowsy_ratio,"absenceCount":self.absence_count,
            "absenceTimeSec":round(absence_total, 3),"seatedPercentage":round(self.seated_percentage, 3),
            "totalMeasurementTimeSec":round(session_elapsed, 3),"focusedTimeSec":round(self.focused_time_sec, 3),
            "concentrationScore":self.latest_concentration_score})
        send_to_gas_async({"sheet":"Vitals","timestamp":ts,"subjectId":self.subject_id,
            "heartRate":self.latest_hr,"systolicBP":self.latest_sbp,"diastolicBP":self.latest_dbp})
        if blink_calib_ready:
            self.status_label.setText(f"GAS送信 {time.strftime('%H:%M:%S')}")

# ==============================================================
if __name__ == "__main__":
    app = QApplication(sys.argv)
    w = IntegratedMonitorWindow()
    w.show()
    sys.exit(app.exec())
