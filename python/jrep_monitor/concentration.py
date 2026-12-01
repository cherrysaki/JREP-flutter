# -*- coding: utf-8 -*-
"""
★★★ 集中度の推定（ワークショップで編集するファイル） ★★★

アプリは毎フレーム（約30回/秒）、カメラ映像から計算した「生データ」を
FocusFeatures にまとめて、このファイルの 2 つの関数に渡します。

    compute_concentration_score(f)  ->  (スコア 0〜100, 減点の内訳)
    judge_focused(score, f)         ->  True（集中している） / False

アプリ画面右の「生データ」パネルに、FocusFeatures の各値と減点の内訳が
リアルタイムで表示されます。その値を見ながら、下の「調整できる数字」を
変えたり、関数の中身を書き換えたりして、判定がどう変わるか試してください。

ファイルを保存すると、計測中のアプリにすぐ反映されます（再起動は不要）。
画面右の「数字を調整」タブでは、下の「調整できる数字」をその場で変えられます。

ワークショップ資料の「Score = w₁x₁ + w₂x₂ + …」との対応:
  x（正規化した特徴量） = ramp(ズレ, ○○_LIMIT)   … 0〜1 に揃えた値
  w（重み）            = ○○_WEIGHT
  スコア               = 100 − Σ w·x （ズレが大きいほど引かれる）
カメラなしで試すときは:  python tools/try_concentration.py
記録した生データに当て直すときは:  python tools/rescore_csv.py logs/<ファイル名>.csv
"""

from dataclasses import dataclass, asdict
from typing import Dict, Optional, Tuple


# ======================================================================
# 生データ（アプリから渡される値）
# ======================================================================
@dataclass
class FocusFeatures:
    # --- 頭の向き（度）。0 が正面。直近5フレームの平均 ---
    yaw: float = 0.0      # 左右の首振り（＋/− で左右）
    pitch: float = 0.0    # 上下のうなずき（＋/− で上下）
    roll: float = 0.0     # 首のかしげ
    # 頭の揺れ（直近5フレームの標準偏差。大きいほどキョロキョロ・そわそわ）
    yaw_std: float = 0.0
    pitch_std: float = 0.0

    # --- 視線（黒目が目のどこにあるか） ---
    gaze_x: float = 0.5   # 0.5 付近が正面。左右を見ると 0.5 から離れる
    gaze_y: float = 0.45  # 0.45 付近が正面。上下を見ると 0.45 から離れる
    gaze_x_std: float = 0.0  # 視線の揺れ（左右）
    gaze_y_std: float = 0.0  # 視線の揺れ（上下）

    # --- 目・眠気 ---
    ear: float = 0.3                 # 目の開き（縦幅/横幅）。閉じると小さくなる
    blink_rate_per_min: float = 15.0 # 瞬きの回数（回/分）
    drowsy_ratio: float = 0.0        # 直近30秒で目が細かった時間の割合（0〜1）

    # --- 顔の位置・大きさ ---
    face_x: float = 0.0           # 顔の横位置（−1 左端 〜 ＋1 右端）
    face_y: float = 0.0           # 顔の縦位置（−1 上端 〜 ＋1 下端）
    face_area_ratio: float = 0.0  # 顔が画面に占める割合（近いほど大きい）

    # --- セッション全体 ---
    seated_percentage: float = 100.0  # 計測開始からの着席率（%）
    elapsed_sec: float = 0.0          # 計測開始からの経過時間（秒）

    # --- 心拍（顔の色の変化から推定。出るまで数十秒かかり、その間は None） ---
    heart_rate: Optional[float] = None

    def to_dict(self) -> Dict[str, Optional[float]]:
        return asdict(self)


# ======================================================================
# 調整できる数字（まずはここを変えてみる）
# ----------------------------------------------------------------------
# 減点 = min(ズレ / ○○_LIMIT, 1) × ○○_WEIGHT
#   LIMIT : このズレで減点が最大になる（小さくすると厳しくなる）
#   WEIGHT: 減点の最大値（大きくするとその項目を重視する）
# ======================================================================

# 集中とみなすスコア（これ以上なら「集中している」）
FOCUS_THRESHOLD = 60

# 頭の向き（度）
HEAD_YAW_LIMIT, HEAD_YAW_WEIGHT = 30.0, 16
HEAD_PITCH_LIMIT, HEAD_PITCH_WEIGHT = 22.0, 10
HEAD_ROLL_LIMIT, HEAD_ROLL_WEIGHT = 25.0, 4

# 頭の揺れ（度の標準偏差）
HEAD_YAW_STD_LIMIT, HEAD_YAW_STD_WEIGHT = 8.0, 18
HEAD_PITCH_STD_LIMIT, HEAD_PITCH_STD_WEIGHT = 6.0, 8

# 視線の位置: 正面（x=0.5, y=0.45）から ALLOW までのズレは減点しない
GAZE_X_CENTER, GAZE_X_ALLOW, GAZE_X_RANGE, GAZE_X_WEIGHT = 0.5, 0.18, 0.18, 10
GAZE_Y_CENTER, GAZE_Y_ALLOW, GAZE_Y_RANGE, GAZE_Y_WEIGHT = 0.45, 0.28, 0.25, 8

# 視線の揺れ
GAZE_X_STD_LIMIT, GAZE_X_STD_WEIGHT = 0.12, 6
GAZE_Y_STD_LIMIT, GAZE_Y_STD_WEIGHT = 0.18, 4

# 眠気（drowsy_ratio がこの割合で減点最大）
DROWSY_LIMIT, DROWSY_WEIGHT = 0.35, 22

# 目の開き（EAR がこれ未満なら減点）
EAR_VERY_LOW, EAR_VERY_LOW_PENALTY = 0.17, 14
EAR_LOW, EAR_LOW_PENALTY = 0.2, 7

# 瞬き（回/分）: 少なすぎ・多すぎで減点
BLINK_TOO_FEW, BLINK_TOO_FEW_PENALTY = 4, 5
BLINK_TOO_MANY, BLINK_TOO_MANY_PENALTY = 32, 7


# ======================================================================
# 計算に使う小さな道具
# ======================================================================
def ramp(value: float, limit: float) -> float:
    """|value| が 0 → 0、limit 以上 → 1 になる（その間は直線）"""
    if limit <= 0:
        return 1.0
    return min(abs(value) / limit, 1.0)


def over(value: float, allow: float, width: float) -> float:
    """|value| が allow までは 0、そこから width だけ超えると 1 になる"""
    excess = abs(value) - allow
    if excess <= 0:
        return 0.0
    return min(excess / width, 1.0) if width > 0 else 1.0


# ======================================================================
# スコアの計算（ここを書き換えると、計算方法そのものを変えられる）
# ======================================================================
def compute_concentration_score(f: FocusFeatures) -> Tuple[int, Dict[str, float]]:
    """生データから 0〜100 の集中スコアを出す。

    戻り値: (スコア, 減点の内訳)
      減点の内訳は {"項目名": 減点} の辞書。アプリの「生データ」パネルに表示される。
      新しい項目を足したら、ここに入れておくと画面で確認できる。
    """
    penalties: Dict[str, float] = {}

    penalties["頭の向き"] = (
        ramp(f.yaw, HEAD_YAW_LIMIT) * HEAD_YAW_WEIGHT
        + ramp(f.pitch, HEAD_PITCH_LIMIT) * HEAD_PITCH_WEIGHT
        + ramp(f.roll, HEAD_ROLL_LIMIT) * HEAD_ROLL_WEIGHT
    )
    penalties["頭の揺れ"] = (
        ramp(f.yaw_std, HEAD_YAW_STD_LIMIT) * HEAD_YAW_STD_WEIGHT
        + ramp(f.pitch_std, HEAD_PITCH_STD_LIMIT) * HEAD_PITCH_STD_WEIGHT
    )
    penalties["視線の位置"] = (
        over(f.gaze_x - GAZE_X_CENTER, GAZE_X_ALLOW, GAZE_X_RANGE) * GAZE_X_WEIGHT
        + over(f.gaze_y - GAZE_Y_CENTER, GAZE_Y_ALLOW, GAZE_Y_RANGE) * GAZE_Y_WEIGHT
    )
    penalties["視線の揺れ"] = (
        ramp(f.gaze_x_std, GAZE_X_STD_LIMIT) * GAZE_X_STD_WEIGHT
        + ramp(f.gaze_y_std, GAZE_Y_STD_LIMIT) * GAZE_Y_STD_WEIGHT
    )
    penalties["眠気"] = ramp(f.drowsy_ratio, DROWSY_LIMIT) * DROWSY_WEIGHT

    if f.ear < EAR_VERY_LOW:
        penalties["目の開き"] = EAR_VERY_LOW_PENALTY
    elif f.ear < EAR_LOW:
        penalties["目の開き"] = EAR_LOW_PENALTY
    else:
        penalties["目の開き"] = 0.0

    if f.blink_rate_per_min < BLINK_TOO_FEW:
        penalties["瞬き"] = BLINK_TOO_FEW_PENALTY
    elif f.blink_rate_per_min > BLINK_TOO_MANY:
        penalties["瞬き"] = BLINK_TOO_MANY_PENALTY
    else:
        penalties["瞬き"] = 0.0

    score = 100.0 - sum(penalties.values())
    return int(max(0, min(100, round(score)))), penalties


def judge_focused(score: Optional[int], f: Optional[FocusFeatures]) -> bool:
    """スコア（と生データ）から「集中している / いない」を決める。

    例: 眠気が強いときはスコアに関係なく「集中していない」にする
        if f is not None and f.drowsy_ratio > 0.5:
            return False
    """
    if score is None:
        return False
    return score >= FOCUS_THRESHOLD
