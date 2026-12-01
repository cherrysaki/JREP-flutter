import 'dart:convert';
import 'dart:js_interop';

import 'package:flutter/foundation.dart';
import 'package:web/web.dart' as web;

import '../monitor/camera_monitor.dart' show kGasUrl;

/// GAS は CORS ヘッダーを返さないため no-cors（text/plain）で送る。
/// レスポンスは読めないので、ネットワークエラー以外は成功扱い。
Future<void> postToGas(Map<String, Object?> payload) async {
  try {
    final headers = web.Headers()
      ..set('Content-Type', 'text/plain;charset=utf-8');
    await web.window
        .fetch(
          kGasUrl.toJS,
          web.RequestInit(
            method: 'POST',
            mode: 'no-cors',
            headers: headers,
            body: jsonEncode(payload).toJS,
            keepalive: true,
          ),
        )
        .toDart;
  } catch (e) {
    debugPrint('postToGas error (${payload['sheet']}): $e');
  }
}
