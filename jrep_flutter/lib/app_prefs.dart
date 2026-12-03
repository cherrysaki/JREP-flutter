import 'package:shared_preferences/shared_preferences.dart';

/// SwiftUI の @AppStorage / UserDefaults に相当する永続化ラッパー。
/// キー名は Swift 版と同一。
class AppPrefs {
  static late SharedPreferences _prefs;

  static Future<void> init() async {
    _prefs = await SharedPreferences.getInstance();
  }

  static String get subjectId => _prefs.getString('subjectID') ?? '';
  static set subjectId(String v) => _prefs.setString('subjectID', v);

  static String get currentScreen =>
      _prefs.getString('currentScreen') ?? 'home';
  static set currentScreen(String v) => _prefs.setString('currentScreen', v);

  static String get sessionId => _prefs.getString('sessionId') ?? '';
  static set sessionId(String v) => _prefs.setString('sessionId', v);

  static double get sessionStartedAt =>
      _prefs.getDouble('sessionStartedAt') ?? 0;
  static set sessionStartedAt(double v) =>
      _prefs.setDouble('sessionStartedAt', v);

  static int get afterBreakSurveyCount =>
      _prefs.getInt('afterBreakSurveyCount') ?? 0;
  static set afterBreakSurveyCount(int v) =>
      _prefs.setInt('afterBreakSurveyCount', v);

  static int get afterWorkSurveyCount =>
      _prefs.getInt('afterWorkSurveyCount') ?? 0;
  static set afterWorkSurveyCount(int v) =>
      _prefs.setInt('afterWorkSurveyCount', v);

  static double get workStartedAt => _prefs.getDouble('workStartedAt') ?? 0;
  static set workStartedAt(double v) => _prefs.setDouble('workStartedAt', v);

  static double get breakStartedAt => _prefs.getDouble('breakStartedAt') ?? 0;
  static set breakStartedAt(double v) => _prefs.setDouble('breakStartedAt', v);

  // 休憩を終えた時刻（休憩後アンケートで休憩時間を自動入力するため）
  static double get breakEndedAt => _prefs.getDouble('breakEndedAt') ?? 0;
  static set breakEndedAt(double v) => _prefs.setDouble('breakEndedAt', v);

  /// 休憩した秒数（休憩の開始・終了時刻が両方あるときだけ。なければ null）
  static int? get breakDurationSec {
    final start = breakStartedAt;
    final end = breakEndedAt;
    if (start <= 0 || end <= 0 || end < start) return null;
    return (end - start).round();
  }

  // 今回のセッションで初回のみ／1日1回の項目を聞くか（リロード時の復元用）
  static bool get sessionNeedsProfile =>
      _prefs.getBool('sessionNeedsProfile') ?? true;
  static set sessionNeedsProfile(bool v) =>
      _prefs.setBool('sessionNeedsProfile', v);

  static bool get sessionNeedsDaily =>
      _prefs.getBool('sessionNeedsDaily') ?? true;
  static set sessionNeedsDaily(bool v) =>
      _prefs.setBool('sessionNeedsDaily', v);

  static void removeWorkStartedAt() => _prefs.remove('workStartedAt');
  static void removeBreakStartedAt() {
    _prefs.remove('breakStartedAt');
    _prefs.remove('breakEndedAt');
  }

  // 途中で閉じたセッションを捨てる基準（秒）
  // 実験全体（事前アンケート＋作業90分＋休憩20分＋作業90分）の上限
  static const _maxSessionSeconds = 5 * 60 * 60;
  // 作業90分・休憩20分を過ぎてからの猶予
  static const _graceSeconds = 30 * 60;
  static const _maxWorkSeconds = 90 * 60;
  static const _maxBreakSeconds = 20 * 60;

  /// 起動時に呼ぶ。途中で閉じた古いセッションが残っていればホームに戻す。
  /// 戻した場合は true。
  static bool discardStaleSession() {
    final screen = currentScreen;
    if (screen == 'home') return false;

    final now = DateTime.now().millisecondsSinceEpoch / 1000.0;
    bool olderThan(double startedAt, int limit) =>
        startedAt > 0 && now - startedAt > limit;

    final stale =
        sessionStartedAt <= 0 ||
        olderThan(sessionStartedAt, _maxSessionSeconds) ||
        (screen == 'displayRecord' &&
            olderThan(workStartedAt, _maxWorkSeconds + _graceSeconds)) ||
        (screen == 'breakView' &&
            olderThan(breakStartedAt, _maxBreakSeconds + _graceSeconds));
    if (!stale) return false;

    afterBreakSurveyCount = 0;
    afterWorkSurveyCount = 0;
    currentScreen = 'home';
    sessionId = '';
    sessionStartedAt = 0;
    removeWorkStartedAt();
    removeBreakStartedAt();
    return true;
  }
}
