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
    await FirebaseFirestore.instance.collection('focusFlag').doc(docId).set({
      'subjectId': subjectId,
      'source': 'FocusStatus',
      'isFocused': isFocused,
      'timestamp': Timestamp.fromDate(timestamp),
      'updatedAt': FieldValue.serverTimestamp(),
    }, SetOptions(merge: true));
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
// 回答はプルダウン・選択ボタンで集め、スプレッドシートには従来と同じ列名の
// 文字列（例: "週3回・30分〜1時間"）にまとめて送る。
// ---------------------------------------------------------------------------

/// 選択肢（画面に出す文言がそのまま記録される）
class SurveyOptions {
  static final ages = [for (var a = 15; a <= 80; a++) a];
  static const grades = [
    '学部1年',
    '学部2年',
    '学部3年',
    '学部4年',
    '修士1年',
    '修士2年',
    '博士課程',
    '教職員',
    'その他',
  ];
  static const exerciseDays = [0, 1, 2, 3, 4, 5, 6, 7];
  static const exerciseMinutes = ['30分未満', '30分〜1時間', '1〜2時間', '2時間以上'];
  static const chronotypes = ['朝型', '昼型', '夜型', '一定でない', 'わからない'];
  static final sleepHours = [for (var h = 4; h <= 24; h++) h / 2]; // 2.0〜12.0
  static const alcohol = ['飲んでいない', '少し（1杯程度）', '2〜3杯', '4杯以上'];
  static const mealNames = ['朝食', '昼食', '夕食'];
  static const mealStatus = ['食べた', '食べていない', 'これから'];
  static final hours = [for (var h = 5; h <= 23; h++) h];
  static const caffeineCups = [0, 1, 2, 3, 4];
  static const caffeineTypes = ['コーヒー', '緑茶・紅茶', 'エナジードリンク', 'コーラなど', 'その他'];
  static const discomfort = [
    'なし',
    '頭痛',
    '肩こり・首こり',
    '腰痛',
    '目の疲れ・かすみ',
    '胃腸の不調',
    'だるさ',
    'その他',
  ];
  static const distraction = [
    '周囲の話し声・騒音',
    'スマホの通知',
    'SNS・動画が気になる',
    '眠気・睡眠不足',
    '空腹・満腹',
    '暑さ・寒さ',
    '疲れ',
    '悩み・考えごと',
    '特になし',
    'その他',
  ];
  static const breakStyle = [
    '短い休憩をこまめに',
    '長めの休憩をまとめて',
    '散歩・軽い運動',
    'ストレッチ',
    '目を閉じる・仮眠',
    '飲み物・おやつ',
    'スマホを見る',
    '人と話す',
    'その他',
  ];

  static String sleepLabel(double h) => h <= 2
      ? '2時間以下'
      : h >= 12
      ? '12時間以上'
      : '${_num(h)}時間';
  static String cupsLabel(int c) => c == 0
      ? '飲んでいない'
      : c >= 4
      ? '4杯以上'
      : '$c杯';
  static String _num(double v) =>
      v == v.roundToDouble() ? v.toInt().toString() : v.toString();
}

/// 複数選択の回答を「頭痛、その他（○○）」の形にする
String joinChoices(
  Iterable<String> options,
  Set<String> selected,
  String otherText,
) {
  return [
    for (final o in options)
      if (selected.contains(o))
        (o == 'その他' && otherText.trim().isNotEmpty)
            ? 'その他（${otherText.trim()}）'
            : o,
  ].join('、');
}

class MealEntry {
  String? status; // 食べた / 食べていない / これから
  int? hour;
}

class BasicInformation {
  // 初めての被験者だけに聞く
  int? ageYears;
  Gender gender = Gender.noAnswer;
  Handedness handedness = Handedness.right;
  String? grade;
  String affiliation = ''; // 学科・研究室（任意）
  bool? hasDisease;
  String diseaseDetail = '';
  bool? takesMedication;
  String medicationDetail = '';
  int? exerciseDaysPerWeek;
  String? exerciseMinutes;
  String? chronotype;
  // その日の最初の回だけ聞く
  double? sleepHours;
  int? sleepQuality;
  String? alcohol;
  // 毎回聞く
  final Map<String, MealEntry> meals = {
    for (final m in SurveyOptions.mealNames) m: MealEntry(),
  };
  bool? hadSnack;
  int? caffeineCups;
  Set<String> caffeineTypes = {};
  int? caffeineLastHour;

  // ---- スプレッドシート・Firestore に送る値（列名は従来どおり） ----
  String get age => ageYears?.toString() ?? '';

  String get gradeOrAffiliation =>
      [grade ?? '', affiliation.trim()].where((s) => s.isNotEmpty).join(' / ');

  static String _yesNo(bool? v, String detail) => v == null
      ? ''
      : !v
      ? 'なし'
      : detail.trim().isEmpty
      ? 'あり'
      : 'あり（${detail.trim()}）';
  String get currentDiseases => _yesNo(hasDisease, diseaseDetail);
  String get medications => _yesNo(takesMedication, medicationDetail);

  String get exerciseHabit {
    final d = exerciseDaysPerWeek;
    if (d == null) return '';
    if (d == 0) return 'なし';
    return exerciseMinutes == null ? '週$d回' : '週$d回・$exerciseMinutes';
  }

  String get focusChronotype => chronotype ?? '';

  String get sleepDurationYesterdayHours =>
      sleepHours == null ? '' : SurveyOptions._num(sleepHours!);

  String get alcoholYesterday => alcohol ?? '';

  String get mealsAndTimes {
    final parts = <String>[];
    meals.forEach((name, m) {
      if (m.status == null) return;
      parts.add(
        m.status == '食べた'
            ? (m.hour == null ? '$name 食べた' : '$name ${m.hour}時頃')
            : '$name ${m.status}',
      );
    });
    if (hadSnack != null) parts.add('間食 ${hadSnack! ? 'あり' : 'なし'}');
    return parts.join(' / ');
  }

  String get caffeineIntake {
    final c = caffeineCups;
    if (c == null) return '';
    if (c == 0) return 'なし';
    final types = joinChoices(SurveyOptions.caffeineTypes, caffeineTypes, '');
    return [
      SurveyOptions.cupsLabel(c),
      if (types.isNotEmpty) '（$types）',
      if (caffeineLastHour != null) ' 最後は$caffeineLastHour時頃',
    ].join();
  }
}

class MentalStateSurvey {
  int? physicalCondition;
  int? sleepInsufficiency;
  int? stressLevel;
  int? fatigueAwareness;
  int? eyeStrain;
  Set<String> discomfort = {};
  String discomfortOther = '';

  String get physicalDiscomfort =>
      joinChoices(SurveyOptions.discomfort, discomfort, discomfortOther);

  bool get isComplete => [
    physicalCondition,
    sleepInsufficiency,
    stressLevel,
    fatigueAwareness,
    eyeStrain,
  ].every((v) => v != null);
}

class FreeAnswerSurvey {
  Set<String> distraction = {};
  String distractionOther = '';
  Set<String> breakStyle = {};
  String breakStyleOther = '';

  String get distractionFactors =>
      joinChoices(SurveyOptions.distraction, distraction, distractionOther);
  String get effectiveBreakStyle =>
      joinChoices(SurveyOptions.breakStyle, breakStyle, breakStyleOther);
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

  /// 1日1回の項目（心身の状態・自由記述）を聞くか。睡眠・飲酒は毎回聞く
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
      'sleepDurationYesterdayHours': basic.sleepDurationYesterdayHours,
      'sleepQuality': basic.sleepQuality,
      'alcoholYesterday': basic.alcoholYesterday,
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

  /// 作業で進んだ文字数（任意。未入力は null）
  int? charCount;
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
      'charCount': charCount,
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
      'charCount': charCount ?? '',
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
