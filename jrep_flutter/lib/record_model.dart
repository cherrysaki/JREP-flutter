import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:flutter/foundation.dart';
import 'package:uuid/uuid.dart';

import 'gas/gas_client.dart';

// ---------------------------------------------------------------------------
// 画面状態管理（Swift: AppScreen）
// ---------------------------------------------------------------------------
enum AppScreen {
  home('home'),
  basicInfo('basicInfo'),
  mentalSurvey('mentalSurvey'),
  freeSurvey('freeSurvey'),
  displayRecord('displayRecord'),
  afterWorkSurvey('afterWorkSurvey'),
  breakView('breakView'),
  afterBreakSurvey('afterBreakSurvey');

  const AppScreen(this.rawValue);
  final String rawValue;

  static AppScreen fromRaw(String raw) => AppScreen.values.firstWhere(
        (s) => s.rawValue == raw,
        orElse: () => AppScreen.home,
      );
}

// ---------------------------------------------------------------------------
// focusFlag ドキュメント（Swift: FocusFlag）
// ---------------------------------------------------------------------------
class FocusFlag {
  final String? id;
  final String source;
  final String subjectId;
  final DateTime timestamp;
  final bool? isFocused;

  FocusFlag({
    this.id,
    required this.source,
    required this.subjectId,
    required this.timestamp,
    this.isFocused,
  });

  static FocusFlag? fromDoc(DocumentSnapshot<Map<String, dynamic>> doc) {
    final data = doc.data();
    if (data == null) return null;
    final ts = data['timestamp'];
    if (ts is! Timestamp) return null;
    return FocusFlag(
      id: doc.id,
      source: data['source'] as String? ?? '',
      subjectId: data['subjectId'] as String? ?? '',
      timestamp: ts.toDate(),
      isFocused: data['isFocused'] as bool?,
    );
  }
}

// ---------------------------------------------------------------------------
// focusFlag への書き込み（集中度低下アラートは廃止したため監視はしない）
// ---------------------------------------------------------------------------
class FirestoreViewModel {
  /// カメラモニタの集中判定を focusFlag に保存する。
  /// ドキュメントID・フィールドは Cloud Function importFromSheet と同じ形式。
  static Future<void> saveFocusFlag({
    required String subjectId,
    required bool isFocused,
    required DateTime timestamp,
  }) async {
    final iso = timestamp.toUtc().toIso8601String();
    final docId = '${subjectId.replaceAll('/', '_')}_FocusStatus_$iso';
    await FirebaseFirestore.instance.collection('focusFlag').doc(docId).set(
      {
        'subjectId': subjectId,
        'source': 'FocusStatus',
        'isFocused': isFocused,
        'timestamp': Timestamp.fromDate(timestamp),
        'updatedAt': FieldValue.serverTimestamp(),
      },
      SetOptions(merge: true),
    );
  }
}

// ---------------------------------------------------------------------------
// 列挙型と補助
// ---------------------------------------------------------------------------
enum Gender {
  male('male', '男性'),
  female('female', '女性'),
  other('other', 'その他'),
  noAnswer('noAnswer', '回答しない');

  const Gender(this.rawValue, this.label);
  final String rawValue;
  final String label;
}

enum Handedness {
  right('right', '右'),
  left('left', '左'),
  both('both', '両方');

  const Handedness(this.rawValue, this.label);
  final String rawValue;
  final String label;
}

class SleepQualityLabel {
  static String label(int value) {
    switch (value) {
      case 1:
        return '非常に悪い';
      case 2:
        return '悪い';
      case 3:
        return 'ふつう';
      case 4:
        return '良い';
      case 5:
        return '非常に良い';
      default:
        return '';
    }
  }
}

// ---------------------------------------------------------------------------
// 実験セッション（Swift: SessionContext）
// ---------------------------------------------------------------------------
class SessionContext {
  final String subjectId;
  final String sessionId;
  final DateTime startedAt;

  const SessionContext({
    required this.subjectId,
    required this.sessionId,
    required this.startedAt,
  });

  static SessionContext newSession({required String subjectId}) {
    return SessionContext(
      subjectId: subjectId,
      sessionId: const Uuid().v4(),
      startedAt: DateTime.now(),
    );
  }
}

// ---------------------------------------------------------------------------
// 事前アンケートのモデル
// 出題頻度：
//   初回のみ … 基本情報・健康状態・生活習慣
//   1日1回  … 睡眠・飲酒・心身の状態・自由記述
//   毎回     … 食事と時刻・カフェイン
// ---------------------------------------------------------------------------
class BasicInformation {
  // 初回のみ
  String age = '';
  Gender gender = Gender.noAnswer;
  Handedness handedness = Handedness.right;
  String gradeOrAffiliation = '';
  String currentDiseases = '';
  String medications = '';
  String exerciseHabit = '';
  String focusChronotype = '';
  // 1日1回
  String sleepDurationYesterdayHours = '';
  int? sleepQuality;
  String alcoholYesterday = '';
  // 毎回
  String mealsAndTimes = '';
  String caffeineIntake = '';
}

class MentalStateSurvey {
  int? physicalCondition;
  int? sleepInsufficiency;
  int? stressLevel;
  int? fatigueAwareness;
  int? eyeStrain;
  String physicalDiscomfort = '';

  bool get isComplete => [
        physicalCondition,
        sleepInsufficiency,
        stressLevel,
        fatigueAwareness,
        eyeStrain,
      ].every((v) => v != null);
}

class FreeAnswerSurvey {
  String distractionFactors = '';
  String effectiveBreakStyle = '';
}

// ---------------------------------------------------------------------------
// 被験者ごとの回答状況（Firestore: subjects/{subjectId}）
// ---------------------------------------------------------------------------
class SubjectStatus {
  final bool profileCompleted;
  final String? lastDailySurveyDate;

  const SubjectStatus({
    required this.profileCompleted,
    required this.lastDailySurveyDate,
  });

  bool get needsProfile => !profileCompleted;
  bool get needsDaily => lastDailySurveyDate != todayString();

  static String todayString() {
    final d = DateTime.now();
    return '${d.year.toString().padLeft(4, '0')}-'
        '${d.month.toString().padLeft(2, '0')}-'
        '${d.day.toString().padLeft(2, '0')}';
  }

  static DocumentReference<Map<String, dynamic>> _ref(String subjectId) =>
      FirebaseFirestore.instance
          .collection('subjects')
          .doc(subjectId.replaceAll('/', '_'));

  static Future<SubjectStatus> fetch(String subjectId) async {
    final doc = await _ref(subjectId).get();
    final data = doc.data() ?? const <String, dynamic>{};
    return SubjectStatus(
      profileCompleted: data['profileCompletedAt'] != null,
      lastDailySurveyDate: data['lastDailySurveyDate'] as String?,
    );
  }

  static Future<void> markAnswered({
    required String subjectId,
    required bool profile,
    required bool daily,
  }) async {
    await _ref(subjectId).set({
      'subjectId': subjectId,
      if (profile) 'profileCompletedAt': FieldValue.serverTimestamp(),
      if (daily) 'lastDailySurveyDate': todayString(),
      'updatedAt': FieldValue.serverTimestamp(),
    }, SetOptions(merge: true));
  }
}

// ---------------------------------------------------------------------------
// 事前アンケート ViewModel（Swift: QuestionnaireViewModel）
// 複数画面をまたいで入力を貯め、最後にまとめて送信する。
// ---------------------------------------------------------------------------
class QuestionnaireViewModel {
  final SessionContext session;

  /// 初回のみの項目（基本情報・健康状態・生活習慣）を聞くか
  final bool needsProfile;

  /// 1日1回の項目（睡眠・飲酒・心身の状態・自由記述）を聞くか
  final bool needsDaily;

  final BasicInformation basic = BasicInformation();
  final MentalStateSurvey mental = MentalStateSurvey();
  final FreeAnswerSurvey free = FreeAnswerSurvey();

  QuestionnaireViewModel({
    required this.session,
    this.needsProfile = true,
    this.needsDaily = true,
  });

  /// 最後にまとめて送信（Firestore + スプレッドシート）
  Future<void> submitAll() async {
    final db = FirebaseFirestore.instance;
    final p = needsProfile;
    final d = needsDaily;

    final basicMap = <String, Object?>{
      if (p) ...{
        'age': basic.age,
        'gender': basic.gender.rawValue,
        'handedness': basic.handedness.rawValue,
        'gradeOrAffiliation': basic.gradeOrAffiliation,
        'currentDiseases': basic.currentDiseases,
        'medications': basic.medications,
        'exerciseHabit': basic.exerciseHabit,
        'focusChronotype': basic.focusChronotype,
      },
      if (d) ...{
        'sleepDurationYesterdayHours': basic.sleepDurationYesterdayHours,
        'sleepQuality': basic.sleepQuality,
        'alcoholYesterday': basic.alcoholYesterday,
      },
      'mealsAndTimes': basic.mealsAndTimes,
      'caffeineIntake': basic.caffeineIntake,
    };
    final mentalMap = <String, Object?>{
      if (d) ...{
        'physicalCondition': mental.physicalCondition,
        'sleepInsufficiency': mental.sleepInsufficiency,
        'stressLevel': mental.stressLevel,
        'fatigueAwareness': mental.fatigueAwareness,
        'eyeStrain': mental.eyeStrain,
        'physicalDiscomfort': mental.physicalDiscomfort,
      },
    };
    final freeMap = <String, Object?>{
      if (d) ...{
        'distractionFactors': free.distractionFactors,
        'effectiveBreakStyle': free.effectiveBreakStyle,
      },
    };

    await db.collection('preSurvey').add({
      'subjectId': session.subjectId,
      'sessionId': session.sessionId,
      'source': 'QuestionnaireBundle',
      'createdAt': FieldValue.serverTimestamp(),
      'included': {'profile': p, 'daily': d},
      'payload': {'basic': basicMap, 'mental': mentalMap, 'free': freeMap},
    });

    // 回答状況の記録に失敗しても送信自体は成功扱い（次回また聞かれるだけ）
    try {
      await SubjectStatus.markAnswered(
        subjectId: session.subjectId,
        profile: p,
        daily: d,
      );
    } catch (e) {
      debugPrint('SubjectStatus update error: $e');
    }

    // スプレッドシート（GAS の PreSurvey タブ。聞かなかった項目は空欄）
    await postToGas({
      'sheet': 'PreSurvey',
      'createdAt': DateTime.now().toIso8601String(),
      'subjectId': session.subjectId,
      'sessionId': session.sessionId,
      ...basicMap,
      ...mentalMap,
      ...freeMap,
    });
  }
}

// ---------------------------------------------------------------------------
// 作業後アンケート ViewModel（Swift: AfterWorkSurveyViewModel）
// ---------------------------------------------------------------------------
class AfterWorkSurveyViewModel {
  final SessionContext session;
  int? concentration;
  int? fatigue;
  int? comfort;
  int count;

  AfterWorkSurveyViewModel({this.count = 1, required this.session});

  Future<void> submit() async {
    await FirebaseFirestore.instance.collection('afterWorkSurvey').add({
      'subjectId': session.subjectId,
      'sessionId': session.sessionId,
      'count': count,
      'concentration': concentration,
      'fatigue': fatigue,
      'comfort': comfort,
      'createdAt': FieldValue.serverTimestamp(),
    });
    await postToGas({
      'sheet': 'AfterWorkSurvey',
      'createdAt': DateTime.now().toIso8601String(),
      'subjectId': session.subjectId,
      'sessionId': session.sessionId,
      'count': count,
      'concentration': concentration,
      'fatigue': fatigue,
      'comfort': comfort,
    });
  }
}

// ---------------------------------------------------------------------------
// 休憩後アンケート ViewModel（Swift: AfterBreakSurveyViewModel）
// ---------------------------------------------------------------------------
class AfterBreakSurveyViewModel {
  final SessionContext session;
  String activity = '';
  int? recovery;
  String breakDuration = '';
  int count;

  AfterBreakSurveyViewModel({this.count = 1, required this.session});

  Future<void> submit() async {
    await FirebaseFirestore.instance.collection('afterBreakSurvey').add({
      'subjectId': session.subjectId,
      'sessionId': session.sessionId,
      'count': count,
      'activity': activity,
      'recovery': recovery,
      'breakDuration': breakDuration,
      'createdAt': FieldValue.serverTimestamp(),
    });
    await postToGas({
      'sheet': 'AfterBreakSurvey',
      'createdAt': DateTime.now().toIso8601String(),
      'subjectId': session.subjectId,
      'sessionId': session.sessionId,
      'count': count,
      'activity': activity,
      'recovery': recovery,
      'breakDuration': breakDuration,
    });
  }
}
