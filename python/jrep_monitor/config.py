# -*- coding: utf-8 -*-
"""アプリ全体の設定値。

集中度の判定に使う数字は concentration.py にあります（ワークショップではそちらを編集）。
ここにはカメラ・送信先・通知のタイミングなど、判定以外の設定を置いています。
"""

import os

# ---- カメラ ----------------------------------------------------------
# まず試すカメラ番号。開けなければ 0, 1, 2 の順に試す。
# macOS で iPhone（連携カメラ）が選ばれてしまう場合は 0 にする。
CAMERA_INDEX = 1

# ---- GAS（スプレッドシート）送信 ---------------------------------------
GAS_ENABLED = True  # 起動時に --no-gas を付けると False になる
GAS_URL = "https://script.google.com/macros/s/AKfycbyGJFZh7AWT2iZyngQ89d8_zcZqndLFlXsmpF9_FnEl7YOe1c9nE6V-QsYj66TGNXU4gg/exec"
# gas/Code.gs の SHARED_SECRET と同じ値を設定すると、送信ペイロードに
# token を付与して認証する。空文字なら付与しない（初期状態）。
GAS_SHARED_SECRET = ""
SEND_INTERVAL = 60  # 秒ごとにスプレッドシートへ送る

# ---- 瞬き・眠気・離席 --------------------------------------------------
BLINK_WINDOW_SEC = 60       # 瞬き頻度を数える時間幅（秒）
BLINK_FALSE_THRESHOLD = 10  # 集中スコアがまだ出ていないときの予備判定（瞬き回数がこれ未満なら集中）
DROWSY_WINDOW_SEC = 30      # 眠気割合を計算する時間幅（秒）
EAR_DROWSY_THRESHOLD = 0.19 # 虹彩モデルの EAR がこれ未満のフレームを「眠そう」とみなす
ABSENCE_THRESHOLD_SEC = 10.0  # 顔がこの秒数見えなければ離席とみなす

# ---- 通知 -----------------------------------------------------------
NOT_FOCUSED_NOTIFY_DELAY_SEC = 120.0     # 集中していない状態がこの秒数続いたら休憩を促す
NOT_FOCUSED_NOTIFY_COOLDOWN_SEC = 600.0
FACE_CLOSE_AREA_RATIO_THRESHOLD = 0.20   # 顔が画面のこの割合以上を占めたら「近すぎ」
FACE_CLOSE_NOTIFY_DELAY_SEC = 20.0
FACE_CLOSE_NOTIFY_COOLDOWN_SEC = 3600.0

# ---- 生データの記録（CSV） ----------------------------------------------
# 計測中の特徴量とスコアを python/logs/ に保存する。
# tools/rescore_csv.py で、編集した判定関数を同じデータに当て直せる。
LOG_ENABLED = True
LOG_INTERVAL_SEC = 0.5
LOG_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "logs"))
