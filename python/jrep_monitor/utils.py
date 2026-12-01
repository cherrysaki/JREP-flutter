# -*- coding: utf-8 -*-
"""ログ出力・時間表示などの小物"""

import time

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
