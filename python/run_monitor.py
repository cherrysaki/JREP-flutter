# -*- coding: utf-8 -*-
"""集中度モニターを起動する。

    python run_monitor.py               # 通常起動
    python run_monitor.py --no-gas      # スプレッドシートに送らない（ワークショップ・試行用）
    python run_monitor.py --camera 0    # カメラ番号を指定
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from jrep_monitor import config  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="JREP 集中度モニター")
    parser.add_argument("--no-gas", action="store_true", help="スプレッドシート(GAS)に送信しない")
    parser.add_argument("--camera", type=int, default=None, help="最初に試すカメラ番号")
    parser.add_argument("--no-log", action="store_true", help="生データを logs/ に記録しない")
    args = parser.parse_args()

    if args.no_gas:
        config.GAS_ENABLED = False
        print("GAS 送信: オフ")
    if args.camera is not None:
        config.CAMERA_INDEX = args.camera
    if args.no_log:
        config.LOG_ENABLED = False

    from jrep_monitor.app import main as run_app
    run_app()


if __name__ == "__main__":
    main()
