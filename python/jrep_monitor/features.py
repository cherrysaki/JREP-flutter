# -*- coding: utf-8 -*-
"""顔ランドマークから集中度の材料になる「生データ」を計算する。

- 頭の向き（yaw / pitch / roll）
- 視線の位置（gaze_x / gaze_y）
- 目の開き具合（EAR）
- 顔の位置・大きさ

ここで出した値が concentration.py の FocusFeatures に入る。
"""

import math

import cv2
import numpy as np

# MediaPipe FaceMesh (refine_landmarks=True) のランドマーク番号。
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
# 虹彩: 469〜472 は 33/133 側の目、474〜477 は 263/362 側の目の黒目
# （all3.py では左右が逆で、視線 y が常に 6〜8 になっていたのを修正）
LEFT_IRIS = [469, 470, 471, 472]
RIGHT_IRIS = [474, 475, 476, 477]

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
    # det は (N,3) のピクセル座標ndarray（landmarks/face.py参照）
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
    # 3Dモデルとカメラの座標系の上下が逆なので、正面を向いていても pitch が
    # +180° と -180° 付近を行き来する。正面 = 0° になるよう ±180° ずらして揃える。
    pitch = pitch - 180.0 if pitch > 0 else pitch + 180.0
    return {"pitch": float(pitch), "yaw": float(yaw), "roll": float(roll)}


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


def compute_gaze_and_ear(det):
    """1フレーム分の視線位置 (gaze_x, gaze_y) と目の開き (EAR) を返す。

    gaze_x: 0.5 付近が正面。左右を見ると 0.5 から離れる。
    gaze_y: 0.45 付近が正面（黒目の中心が上まぶたから目の高さの何割の位置か）。
    EAR   : 目の縦幅 / 横幅。目を閉じる・眠いと小さくなる。
    """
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
    gaze_x = (l_gx + (1.0 - r_gx)) / 2.0
    gaze_y = (l_gy + r_gy) / 2.0
    ear = (
        eye_aspect_ratio_from_det(det, LEFT_EYE_OUTER, LEFT_EYE_INNER, LEFT_EYE_UP, LEFT_EYE_DOWN) +
        eye_aspect_ratio_from_det(det, RIGHT_EYE_OUTER, RIGHT_EYE_INNER, RIGHT_EYE_UP, RIGHT_EYE_DOWN)
    ) / 2.0
    return float(gaze_x), float(gaze_y), float(ear)
