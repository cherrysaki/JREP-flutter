# -*- coding: utf-8 -*-
"""GAS（スプレッドシート）への送信と、macOS の通知"""

import subprocess
import threading

import requests

from . import config


def send_to_gas_async(payload):
    if not config.GAS_ENABLED:
        return
    if config.GAS_SHARED_SECRET:
        payload = {**payload, "token": config.GAS_SHARED_SECRET}

    def _send():
        try:
            requests.post(config.GAS_URL, json=payload, timeout=10, allow_redirects=True)
        except Exception as e:
            print("POST error:", e)
    threading.Thread(target=_send, daemon=True).start()


def send_break_notification_async(title, message):
    script = f'display notification "{message}" with title "{title}" sound name "Glass"'

    def _send():
        try:
            subprocess.run(["osascript", "-e", script], check=False)
        except Exception as e:
            print("Notification error:", e)
    threading.Thread(target=_send, daemon=True).start()
