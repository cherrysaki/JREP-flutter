# -*- coding: utf-8 -*-
"""カメラなしで concentration.py を試す。

いくつかの「場面」の生データを判定関数に通して、スコアと減点の内訳を表示します。
concentration.py を編集したら、まずこれで動くか・判定がどう変わるかを確かめてください。

    python tools/try_concentration.py
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from jrep_monitor.concentration import (  # noqa: E402
    FocusFeatures, compute_concentration_score, judge_focused,
)

# 場面ごとの生データ（値はだいたいの目安）
SCENES = {
    "正面を見て作業中": FocusFeatures(),
    "スマホを見ている（下を向く）": FocusFeatures(pitch=25, gaze_y=0.9),
    "よそ見（横を向く）": FocusFeatures(yaw=35, gaze_x=0.85),
    "キョロキョロしている": FocusFeatures(yaw_std=9, pitch_std=5, gaze_x_std=0.15),
    "眠そう": FocusFeatures(ear=0.16, drowsy_ratio=0.5, blink_rate_per_min=3),
    "瞬きが多い": FocusFeatures(blink_rate_per_min=40),
}


def main():
    for name, f in SCENES.items():
        score, penalties = compute_concentration_score(f)
        focused = judge_focused(score, f)
        detail = ", ".join(f"{k} -{v:.1f}" for k, v in penalties.items() if v)
        print(f"{name:<18} スコア {score:>3}  {'集中' if focused else '非集中':<4}  {detail or '減点なし'}")


if __name__ == "__main__":
    main()
