# -*- coding: utf-8 -*-
"""記録した生データ（logs/features_*.csv）に、今の concentration.py を当て直す。

計測し直さなくても、数字や計算を変えたときに判定がどう変わるかを比べられます。

    python tools/rescore_csv.py logs/features_subject01_20261201_130000.csv
    python tools/rescore_csv.py logs/features_*.csv --out logs/rescored.csv
"""

import argparse
import csv
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from jrep_monitor.concentration import (  # noqa: E402
    FocusFeatures, compute_concentration_score, judge_focused,
)

FEATURE_KEYS = list(FocusFeatures().to_dict().keys())


def rescore(path, writer=None):
    rows = list(csv.DictReader(open(path, encoding="utf-8-sig")))
    if not rows:
        print(f"{path}: データがありません")
        return
    old_focus = new_focus = changed = 0
    old_scores, new_scores = [], []
    for row in rows:
        f = FocusFeatures(**{k: float(row[k]) for k in FEATURE_KEYS if row.get(k) not in (None, "")})
        score, penalties = compute_concentration_score(f)
        focused = bool(judge_focused(score, f))
        old = row.get("is_focused") == "1"
        old_focus += old; new_focus += focused; changed += (old != focused)
        if row.get("score") not in (None, ""):
            old_scores.append(float(row["score"]))
        new_scores.append(score)
        if writer is not None:
            writer.writerow({**row, "new_score": score, "new_is_focused": int(focused),
                             **{f"penalty_{k}": round(v, 2) for k, v in penalties.items()}})
    n = len(rows)
    avg = lambda xs: sum(xs) / len(xs) if xs else float("nan")  # noqa: E731
    print(f"{os.path.basename(path)}  ({n} 行)")
    print(f"  平均スコア   記録時 {avg(old_scores):5.1f}  →  今の判定 {avg(new_scores):5.1f}")
    print(f"  集中の割合   記録時 {old_focus / n * 100:5.1f}%  →  今の判定 {new_focus / n * 100:5.1f}%")
    print(f"  判定が変わった行: {changed} / {n}")


def main():
    parser = argparse.ArgumentParser(description="生データ CSV を今の判定関数で再判定する")
    parser.add_argument("csv", nargs="+", help="logs/ にある features_*.csv")
    parser.add_argument("--out", help="1行ごとの新しいスコアと減点の内訳を書き出す CSV")
    args = parser.parse_args()

    writer = out = None
    if args.out:
        out = open(args.out, "w", newline="", encoding="utf-8-sig")
    for path in args.csv:
        if out is not None and writer is None:
            header = next(csv.reader(open(path, encoding="utf-8-sig")))
            _, penalties = compute_concentration_score(FocusFeatures())
            writer = csv.DictWriter(out, fieldnames=header + ["new_score", "new_is_focused"]
                                    + [f"penalty_{k}" for k in penalties], extrasaction="ignore")
            writer.writeheader()
        rescore(path, writer)
    if out is not None:
        out.close()
        print(f"書き出しました: {args.out}")


if __name__ == "__main__":
    main()
