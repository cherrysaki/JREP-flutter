# -*- coding: utf-8 -*-
"""瞬き検出（目の開き具合 EAR から瞬きを数える状態機械）"""

import math
import time

import numpy as np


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
