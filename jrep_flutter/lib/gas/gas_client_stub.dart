import 'package:flutter/foundation.dart';

/// Web 以外では送信しない（このアプリは Web で運用している）
Future<void> postToGas(Map<String, Object?> payload) async {
  debugPrint('postToGas skipped (non-web): ${payload['sheet']}');
}
