// スプレッドシート（GAS Webアプリ）への送信。
// GAS の doPost は {sheet: "PreSurvey" | "AfterWorkSurvey" | "AfterBreakSurvey", ...} を受け取り、
// 該当タブに1行追記する。Web では monitor.js と同じく no-cors / text/plain で送る。
export 'gas_client_stub.dart' if (dart.library.js_interop) 'gas_client_web.dart';
