# -*- coding: utf-8 -*-
"""
統合モニター（GUI）: VPG（心拍・推定血圧）+ 瞬き・虹彩追跡 + 集中スコア + GAS送信
カメラ1台を共有して、1画面にすべての指標を表示する。

集中度の計算そのものは concentration.py にある（このファイルは画面と計測の流れ）。
"""

import csv
import importlib
import re
import traceback
import math
import os
import sys
import time
from collections import deque

import cv2
import numpy as np
from scipy import signal

from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QPushButton, QLabel, QMessageBox, QFrame,
    QSpinBox, QDoubleSpinBox, QGroupBox, QLineEdit, QSizePolicy,
    QTabWidget, QScrollArea,
)
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QImage, QPixmap

from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure

from . import concentration, config
from .blink import BlinkStateMachine, compute_eye_metrics
from .config import (
    BLINK_WINDOW_SEC, BLINK_FALSE_THRESHOLD, DROWSY_WINDOW_SEC, EAR_DROWSY_THRESHOLD,
    ABSENCE_THRESHOLD_SEC, NOT_FOCUSED_NOTIFY_DELAY_SEC, NOT_FOCUSED_NOTIFY_COOLDOWN_SEC,
    FACE_CLOSE_AREA_RATIO_THRESHOLD, FACE_CLOSE_NOTIFY_DELAY_SEC, FACE_CLOSE_NOTIFY_COOLDOWN_SEC,
    SEND_INTERVAL,
)
from .features import (
    get_head_pose_from_det, compute_gaze_and_ear, get_face_center_xy,
    compute_face_area_ratio, compute_face_xy, compute_blink_rate_per_min,
)
from .notify import send_to_gas_async, send_break_notification_async
from .utils import log_rate_limited, format_duration_mmss
from .vpg import compute_all_cycles_features

try:
    from .landmarks.face import FaceLandmarksDetector
    from .landmarks.iris import IrisDetector
    IRIS_OK = True
except ImportError as e:
    IRIS_OK = False
    print(f"⚠ 顔ランドマーク/虹彩モデルを読み込めません（{e}）。虹彩機能は無効です。")

SMOOTHING_WINDOW = 5  # 頭の向き・視線・EAR を平均するフレーム数

# 「生データ」パネルに出す項目: (FocusFeatures の属性名, 表示名, 書式)
RAW_FIELDS = [
    ("yaw", "頭の向き 左右 yaw (°)", "{:+.1f}"),
    ("pitch", "頭の向き 上下 pitch (°)", "{:+.1f}"),
    ("roll", "首のかしげ roll (°)", "{:+.1f}"),
    ("yaw_std", "頭の揺れ 左右 yaw_std", "{:.2f}"),
    ("pitch_std", "頭の揺れ 上下 pitch_std", "{:.2f}"),
    ("gaze_x", "視線 左右 gaze_x (正面0.5)", "{:.3f}"),
    ("gaze_y", "視線 上下 gaze_y (正面0.45)", "{:.3f}"),
    ("gaze_x_std", "視線の揺れ gaze_x_std", "{:.3f}"),
    ("gaze_y_std", "視線の揺れ gaze_y_std", "{:.3f}"),
    ("ear", "目の開き ear", "{:.3f}"),
    ("blink_rate_per_min", "瞬き blink_rate_per_min (回/分)", "{:.1f}"),
    ("drowsy_ratio", "眠気 drowsy_ratio (0〜1)", "{:.2f}"),
    ("face_x", "顔の位置 face_x", "{:+.2f}"),
    ("face_y", "顔の位置 face_y", "{:+.2f}"),
    ("face_area_ratio", "顔の大きさ face_area_ratio", "{:.3f}"),
    ("seated_percentage", "着席率 seated_percentage (%)", "{:.0f}"),
    ("heart_rate", "心拍数 heart_rate (bpm, 顔色から推定)", "{:.0f}"),
]


class IntegratedMonitorWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("統合ヘルスモニター")
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1560, screen.width()), min(840, screen.height()-40))
        self._apply_stylesheet()

        self.cap = None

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
        self.latest_features=None
        self.latest_penalties={}
        self.subject_id="unknown"
        self.log_file=None; self.log_writer=None; self.last_log_time=0.0

        self._init_ui()

        self.frame_timer=QTimer(); self.frame_timer.setInterval(33)
        self.frame_timer.timeout.connect(self._on_frame)
        self.analysis_timer=QTimer(); self.analysis_timer.setInterval(1000)
        self.analysis_timer.timeout.connect(self._run_vpg_analysis)
        self.gas_timer=QTimer(); self.gas_timer.setInterval(SEND_INTERVAL*1000)
        self.gas_timer.timeout.connect(self._send_gas)

        # concentration.py が保存されたら自動で読み込み直す（再起動不要）
        self._conc_mtime = self._conc_file_mtime()
        self.reload_timer = QTimer(); self.reload_timer.setInterval(1000)
        self.reload_timer.timeout.connect(self._check_concentration_reload)
        self.reload_timer.start()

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
        tabs = QTabWidget()
        tabs.addTab(self._build_raw_panel(), "生データ")
        tabs.addTab(self._build_tune_panel(), "数字を調整")
        mid.addWidget(tabs, stretch=4)
        root.addLayout(mid)

    # ----------------------------------------------------------
    # 生データ・減点の内訳パネル（concentration.py に渡している値をそのまま表示）
    # ----------------------------------------------------------
    def _build_raw_panel(self):
        card = QFrame(objectName="card")
        vl = QVBoxLayout(card); vl.setContentsMargins(8, 8, 8, 8); vl.setSpacing(4)
        vl.addWidget(QLabel("生データ（concentration.py に渡している値）",
            styleSheet="font-size:12px;font-weight:bold;color:#666;"))
        grid = QGridLayout(); grid.setHorizontalSpacing(10); grid.setVerticalSpacing(1)
        self.raw_value_labels = {}
        for row, (key, title, _) in enumerate(RAW_FIELDS):
            grid.addWidget(QLabel(title, styleSheet="font-size:11px;color:#555;"), row, 0)
            val = QLabel("-", alignment=Qt.AlignRight | Qt.AlignVCenter,
                         styleSheet="font-size:12px;font-family:Menlo,monospace;font-weight:bold;")
            grid.addWidget(val, row, 1)
            self.raw_value_labels[key] = val
        vl.addLayout(grid)

        vl.addWidget(QLabel("減点の内訳（100点からこれを引いたのがスコア）",
            styleSheet="font-size:12px;font-weight:bold;color:#666;margin-top:6px;"))
        self.label_penalties = QLabel("-", styleSheet=
            "font-size:12px;font-family:Menlo,monospace;color:#B71C1C;")
        self.label_penalties.setTextFormat(Qt.PlainText)
        vl.addWidget(self.label_penalties)
        self.label_score_formula = QLabel("-", styleSheet=
            "font-size:13px;font-weight:bold;color:#00695C;")
        vl.addWidget(self.label_score_formula)
        self.label_log_path = QLabel("", styleSheet="font-size:10px;color:#999;")
        self.label_log_path.setWordWrap(True)
        vl.addWidget(self.label_log_path)
        vl.addStretch()
        return card

    # ----------------------------------------------------------
    # 「数字を調整」タブ: concentration.py の冒頭の数字をその場で変える
    # ----------------------------------------------------------
    def _build_tune_panel(self):
        w = QWidget()
        vl = QVBoxLayout(w); vl.setContentsMargins(8, 8, 8, 8); vl.setSpacing(4)
        vl.addWidget(QLabel(
            "concentration.py の冒頭の数字です。変えるとすぐ判定に反映されます。\n"
            "WEIGHT = 重み w（大きいほど重視）、LIMIT = 正規化の幅（小さいほど厳しい）",
            styleSheet="font-size:11px;color:#555;"))
        self.label_conc_status = QLabel("", styleSheet="font-size:11px;")
        self.label_conc_status.setWordWrap(True)
        vl.addWidget(self.label_conc_status)
        btns = QHBoxLayout()
        self.btn_save_params = QPushButton("ファイルに保存")
        self.btn_save_params.clicked.connect(self._save_params_to_file)
        btn_revert = QPushButton("ファイルの値に戻す")
        btn_revert.clicked.connect(lambda: self._reload_concentration(force=True))
        btns.addWidget(self.btn_save_params); btns.addWidget(btn_revert)
        vl.addLayout(btns)
        scroll = QScrollArea(); scroll.setWidgetResizable(True)
        self.tune_body = QWidget()
        self.tune_grid = QGridLayout(self.tune_body)
        self.tune_grid.setVerticalSpacing(2)
        scroll.setWidget(self.tune_body)
        vl.addWidget(scroll, stretch=1)
        self._rebuild_tune_rows()
        self._set_conc_status("concentration.py を読み込みました", ok=True)
        return w

    @staticmethod
    def _tunable_params():
        return [(k, v) for k, v in vars(concentration).items()
                if k.isupper() and isinstance(v, (int, float)) and not isinstance(v, bool)]

    def _rebuild_tune_rows(self):
        while self.tune_grid.count():
            item = self.tune_grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.tune_spins = {}
        for row, (name, value) in enumerate(self._tunable_params()):
            self.tune_grid.addWidget(QLabel(name, styleSheet="font-size:11px;font-family:Menlo,monospace;"), row, 0)
            if isinstance(value, int):
                spin = QSpinBox(); spin.setRange(-1000, 1000)
            else:
                spin = QDoubleSpinBox(); spin.setDecimals(3); spin.setRange(-1000.0, 1000.0)
                spin.setSingleStep(max(abs(value) / 10.0, 0.01))
            spin.setValue(value)
            spin.valueChanged.connect(lambda v, n=name, t=type(value): self._on_param_changed(n, t(v)))
            self.tune_grid.addWidget(spin, row, 1)
            self.tune_spins[name] = spin
        self.tune_grid.setRowStretch(len(self.tune_spins), 1)

    def _on_param_changed(self, name, value):
        setattr(concentration, name, value)
        self._set_conc_status(f"{name} = {value}（未保存。保存しないとアプリを閉じると元に戻ります）", ok=None)

    def _set_conc_status(self, text, ok):
        color = {True: "#1B5E20", False: "#B71C1C", None: "#E65100"}[ok]
        self.label_conc_status.setText(f"{time.strftime('%H:%M:%S')}  {text}")
        self.label_conc_status.setStyleSheet(f"font-size:11px;color:{color};")

    @staticmethod
    def _conc_file_mtime():
        try:
            return os.path.getmtime(concentration.__file__)
        except OSError:
            return None

    def _check_concentration_reload(self):
        mtime = self._conc_file_mtime()
        if mtime is not None and mtime != self._conc_mtime:
            self._reload_concentration()

    def _reload_concentration(self, force=False):
        self._conc_mtime = self._conc_file_mtime()
        try:
            importlib.reload(concentration)
        except Exception as e:
            # 書きかけ・書き間違いでもアプリは止めない（読み込めた所までの判定で動き続ける）
            line = ""
            tb = traceback.extract_tb(e.__traceback__)
            if isinstance(e, SyntaxError) and e.lineno:
                line = f" {e.lineno}行目"
            elif tb:
                line = f" {tb[-1].lineno}行目"
            self._set_conc_status(f"concentration.py にエラーがあります{line}: {e}", ok=False)
            print(f"[concentration.py] 読み込みエラー: {e!r}")
            return
        self._rebuild_tune_rows()
        self._set_conc_status("concentration.py の変更を読み込みました" if not force
                              else "ファイルの値に戻しました", ok=True)
        print("[concentration.py] 読み込み直しました")

    # 「A = 1」「A, B = 1.0, 2」の形の行の数字だけを書き換える
    _ASSIGN_RE = re.compile(
        r"^(?P<names>[A-Z_][A-Z0-9_]*(?:\s*,\s*[A-Z_][A-Z0-9_]*)*)\s*=\s*"
        r"(?P<values>[^#\n]*?)(?P<comment>\s*#.*)?$")

    @staticmethod
    def _fmt_number(v):
        if isinstance(v, int):
            return str(v)
        return repr(round(v, 4)) if not float(v).is_integer() else f"{v:.1f}"

    def _save_params_to_file(self):
        path = concentration.__file__
        current = dict(self._tunable_params())
        try:
            lines = open(path, encoding="utf-8").read().split("\n")
            changed = 0
            for i, line in enumerate(lines):
                m = self._ASSIGN_RE.match(line)
                if not m:
                    continue
                names = [n.strip() for n in m.group("names").split(",")]
                if not all(n in current for n in names):
                    continue
                values = ", ".join(self._fmt_number(current[n]) for n in names)
                new = f"{m.group('names')} = {values}{m.group('comment') or ''}"
                if new != line:
                    lines[i] = new; changed += 1
            open(path, "w", encoding="utf-8").write("\n".join(lines))
        except Exception as e:
            self._set_conc_status(f"保存できませんでした: {e}", ok=False)
            return
        self._set_conc_status(f"concentration.py に保存しました（{changed}行を変更）", ok=True)
        self._conc_mtime = self._conc_file_mtime()

    def _update_raw_panel(self):
        f = self.latest_features
        for key, _, fmt in RAW_FIELDS:
            lbl = self.raw_value_labels[key]
            v = getattr(f, key, None) if f is not None else None
            lbl.setText("-" if v is None else fmt.format(v))
        if self.latest_concentration_score is None or not self.latest_penalties:
            self.label_penalties.setText("-")
            self.label_score_formula.setText("スコア: -")
            return
        lines = [f"{name:<6} -{pt:5.1f}" for name, pt in self.latest_penalties.items()]
        self.label_penalties.setText("\n".join(lines))
        total = sum(self.latest_penalties.values())
        focused = concentration.judge_focused(self.latest_concentration_score, f)
        self.label_score_formula.setText(
            f"100 - {total:.1f} = {self.latest_concentration_score} 点"
            f"  → {'集中' if focused else '非集中'}（基準 {concentration.FOCUS_THRESHOLD} 点）")

    # ----------------------------------------------------------
    # 生データの CSV 記録（tools/rescore_csv.py で再判定に使う）
    # ----------------------------------------------------------
    def _open_feature_log(self):
        self._close_feature_log()
        if not config.LOG_ENABLED:
            return
        os.makedirs(config.LOG_DIR, exist_ok=True)
        safe_id = "".join(c if c.isalnum() or c in "-_" else "_" for c in self.subject_id)
        path = os.path.join(config.LOG_DIR,
            f"features_{safe_id}_{time.strftime('%Y%m%d_%H%M%S')}.csv")
        self.log_file = open(path, "w", newline="", encoding="utf-8-sig")
        fields = ["timestamp"] + list(concentration.FocusFeatures().to_dict().keys()) + ["score", "is_focused"]
        self.log_writer = csv.DictWriter(self.log_file, fieldnames=fields)
        self.log_writer.writeheader()
        self.last_log_time = 0.0
        self.label_log_path.setText(f"記録中: {os.path.relpath(path, os.path.dirname(config.LOG_DIR))}")
        print(f"生データを記録しています: {path}")

    def _write_feature_log(self, now, is_focused):
        if self.log_writer is None or self.latest_features is None:
            return
        if now - self.last_log_time < config.LOG_INTERVAL_SEC:
            return
        self.last_log_time = now
        row = {"timestamp": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))}
        row.update({k: ("" if v is None else round(v, 5))
                    for k, v in self.latest_features.to_dict().items()})
        row["score"] = self.latest_concentration_score
        row["is_focused"] = int(bool(is_focused))
        self.log_writer.writerow(row)

    def _close_feature_log(self):
        if self.log_file is not None:
            self.log_file.close()
        self.log_file = None; self.log_writer = None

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

        # カメラ自動探索 (config.CAMERA_INDEX を優先し、残りを 0,1,2 の順に試す)
        # macOSのContinuity Camera（iPhoneを連携カメラとして使う機能）が
        # 候補に混ざっていると意図しないカメラが選ばれるため、各候補の解像度を
        # ログに出す。どのインデックスがPC側か見分けるのに使う。
        self.cap = None
        for idx in [config.CAMERA_INDEX] + [i for i in (0, 1, 2) if i != config.CAMERA_INDEX]:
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
        self.latest_features=None
        self.latest_penalties={}
        self.face_area_ratio=None
        self._open_feature_log()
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
        self._close_feature_log()
        self.last_focus_eval_time=None
        self.face_area_ratio=None
        self.posture_warning_active=False
        if self.cap: self.cap.release(); self.cap=None
        self.video_label.setText("停止中")
        self.btn_start.setEnabled(True); self.btn_stop.setEnabled(False)
        self.btn_calib.setEnabled(False); self.status_label.setText("停止")
        self._set_blink_calib_ui("瞬き校正: 停止中", done=False)

    # ----------------------------------------------------------
    # フレーム取得（1台共有）
    # ----------------------------------------------------------
    def _on_frame(self):
        if self.cap is None: return
        ret, frame = self.cap.read()
        if not ret:
            self.status_label.setText("⚠ フレーム取得失敗"); return
        display = frame.copy()
        self._process_vpg(frame, display)
        if IRIS_OK and self.face_lm_detector:
            self._process_iris(frame, display)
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
        self._last_t_rel=t_rel; self._last_g2=g2
        # グラフの描き直しは重いので 0.2 秒に 1 回、線のデータだけ差し替える
        now=time.time()
        if now-getattr(self,'_last_plot_time',0.0)<0.2: return
        self._last_plot_time=now
        g2n=(g2-np.mean(g2))/np.std(g2) if np.std(g2)>1e-6 else g2-np.mean(g2)
        if getattr(self,'_vpg_line',None) is None:
            self._vpg_line,=self.ax.plot(t_rel,g2n,color='#00897B',linewidth=1.5)
            self.ax.set_ylim(-3,3); self.ax.axis('off')
        else:
            self._vpg_line.set_data(t_rel,g2n)
        self.ax.set_xlim(0,max(float(t_rel[-1]),1e-3))
        self.canvas.draw_idle()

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
            log_rate_limited("face_lm_detector.predict", e)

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
                le_c,le_i=self.iris_detector.predict(le_img)
                re_c,re_i=self.iris_detector.predict(re_img,isLeft=False)
                ol_c,ol_i=self.iris_detector.postprocess(le_c,le_i,lc)
                or_c,or_i=self.iris_detector.postprocess(re_c,re_i,rc)
                le_ear,lg,_,lct,lw=compute_eye_metrics(ol_c,ol_i,self.prev_left_gaze)
                lb_ev, _, _, l_calib, l_hint = self.left_blinker.update(le_ear, now=now); self.prev_left_gaze=lg
                re_ear,rg,_,rct,rw=compute_eye_metrics(or_c,or_i,self.prev_right_gaze)
                rb_ev, _, _, r_calib, r_hint = self.right_blinker.update(re_ear, now=now); self.prev_right_gaze=rg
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
                log_rate_limited("iris_blink_processing", e, full_traceback=True)

            # ---- 集中スコアリング（生データ → concentration.py） ----
            pose = get_head_pose_from_det(det, w, h)
            if pose is not None:
                self.yaw_hist.append(pose["yaw"])
                self.pitch_hist.append(pose["pitch"])
                self.roll_hist.append(pose["roll"])
                try:
                    gaze_x, gaze_y, mesh_ear = compute_gaze_and_ear(det)
                    self.gaze_x_hist.append(gaze_x)
                    self.gaze_y_hist.append(gaze_y)
                    self.score_ear_hist.append(mesh_ear)
                except Exception as e:
                    log_rate_limited("compute_gaze_and_ear", e)

                if self.gaze_x_hist and self.score_ear_hist:
                    def _std(hist):
                        return float(np.std(hist)) if len(hist) >= 2 else 0.0
                    self.latest_features = concentration.FocusFeatures(
                        yaw=float(np.mean(self.yaw_hist)),
                        pitch=float(np.mean(self.pitch_hist)),
                        roll=float(np.mean(self.roll_hist)),
                        yaw_std=_std(self.yaw_hist),
                        pitch_std=_std(self.pitch_hist),
                        gaze_x=float(np.mean(self.gaze_x_hist)),
                        gaze_y=float(np.mean(self.gaze_y_hist)),
                        gaze_x_std=_std(self.gaze_x_hist),
                        gaze_y_std=_std(self.gaze_y_hist),
                        ear=float(np.mean(self.score_ear_hist)),
                        blink_rate_per_min=rate,
                        drowsy_ratio=self.latest_drowsy_ratio,
                        face_x=float(self.faceX),
                        face_y=float(self.faceY),
                        face_area_ratio=float(self.face_area_ratio or 0.0),
                        seated_percentage=float(self.seated_percentage),
                        elapsed_sec=float(session_elapsed),
                        heart_rate=float(self.latest_hr) if self.latest_hr else None,
                    )
                    try:
                        score, penalties = concentration.compute_concentration_score(self.latest_features)
                        self.latest_concentration_score = int(max(0, min(100, round(score))))
                        self.latest_penalties = dict(penalties or {})
                        is_focused = bool(concentration.judge_focused(self.latest_concentration_score, self.latest_features))
                    except Exception as e:
                        # 編集中の concentration.py にエラーがあってもアプリは止めない
                        log_rate_limited("concentration.py", e, full_traceback=True)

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
            self.latest_features=None
            self.latest_penalties={}
            self._handle_face_absent(now)
            if not calib_ready:
                self._set_blink_calib_ui("瞬き校正中: 顔をカメラ中央に合わせてください", done=False)
                self._draw_blink_calib_overlay(
                    display,
                    "顔をカメラ中央に合わせてください"
                )

        self._update_focused_time(now, is_focused, calib_ready, face_detected)
        self._update_raw_panel()
        self._write_feature_log(now, is_focused)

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
            try:
                is_focused = bool(concentration.judge_focused(self.latest_concentration_score, self.latest_features))
            except Exception as e:
                log_rate_limited("concentration.judge_focused", e)
                is_focused = False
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

    def closeEvent(self, event):
        if self.cap is not None:
            self.stop_monitor()
        self._close_feature_log()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    w = IntegratedMonitorWindow()
    w.show()
    sys.exit(app.exec())
