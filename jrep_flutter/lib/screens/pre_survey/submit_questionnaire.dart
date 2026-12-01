import 'package:flutter/material.dart';

import '../../app_prefs.dart';
import '../../record_model.dart';
import '../display_record_view.dart';
import '../widgets.dart';

/// 事前アンケートを送信して作業画面へ進む。成功したら true。
/// 作業の開始時刻は作業画面のカウントダウン終了時に決めるので、ここではリセットする。
Future<bool> submitQuestionnaireAndStartWork(
  BuildContext context,
  QuestionnaireViewModel vm,
) async {
  try {
    await vm.submitAll();
  } catch (e) {
    if (context.mounted) {
      await showOkDialog(context, title: '送信エラー', message: '$e');
    }
    return false;
  }
  if (!context.mounted) return false;
  AppPrefs.workStartedAt = 0;
  AppPrefs.currentScreen = AppScreen.displayRecord.rawValue;
  Navigator.of(context).push(
    MaterialPageRoute(builder: (_) => DisplayRecordView(session: vm.session)),
  );
  return true;
}
