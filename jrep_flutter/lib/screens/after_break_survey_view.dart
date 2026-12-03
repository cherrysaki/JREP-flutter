import 'package:flutter/material.dart';

import '../app_prefs.dart';
import '../record_model.dart';
import 'display_record_view.dart';
import 'widgets.dart';

/// 休憩後アンケート（Swift: AfterBreakSurveyView）
/// 送信後は2回目の作業（DisplayRecordView）へ。
class AfterBreakSurveyView extends StatefulWidget {
  final AfterBreakSurveyViewModel vm;
  final SessionContext session;
  const AfterBreakSurveyView({
    super.key,
    required this.vm,
    required this.session,
  });

  @override
  State<AfterBreakSurveyView> createState() => _AfterBreakSurveyViewState();
}

class _AfterBreakSurveyViewState extends State<AfterBreakSurveyView> {
  String _activity = '';
  int? _recovery;
  String _breakDuration = '';
  int? _measuredSec;
  bool _isSending = false;

  @override
  void initState() {
    super.initState();
    // 休憩画面で計った時間を自動で入れる（必要なら書き換えられる）
    _measuredSec = AppPrefs.breakDurationSec;
    final sec = _measuredSec;
    if (sec != null) {
      final m = sec ~/ 60;
      final s = sec % 60;
      _breakDuration = s == 0 ? '$m分' : '$m分$s秒';
    }
  }

  Future<void> _submit() async {
    final missing = [
      if (_activity.trim().isEmpty) '休憩時に何をしていたか',
      if (_recovery == null) '回復度合い',
      if (_breakDuration.trim().isEmpty) '休憩時間',
    ];
    if (missing.isNotEmpty) {
      await showOkDialog(
        context,
        title: '入力に不足があります',
        message: '${missing.join('・')}を入力してください。',
      );
      return;
    }
    setState(() => _isSending = true);
    try {
      widget.vm.activity = _activity;
      widget.vm.recovery = _recovery;
      widget.vm.breakDuration = _breakDuration;

      await widget.vm.submit();

      AppPrefs.afterBreakSurveyCount = widget.vm.count;
      if (!mounted) return;
      setState(() => _isSending = false);

      // 作業開始時刻は作業画面のカウントダウン後に決める。休憩タイマーをリセット
      AppPrefs.workStartedAt = 0;
      AppPrefs.breakStartedAt = 0;
      AppPrefs.breakEndedAt = 0;
      AppPrefs.currentScreen = AppScreen.displayRecord.rawValue;
      Navigator.of(context).push(
        MaterialPageRoute(
          builder: (_) => DisplayRecordView(session: widget.session),
        ),
      );
    } catch (e) {
      if (mounted) {
        setState(() => _isSending = false);
        await showOkDialog(context, title: '送信エラー', message: '$e');
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: false,
      child: Scaffold(
        appBar: AppBar(
          title: const Text('休憩後アンケート'),
          centerTitle: true,
          automaticallyImplyLeading: false,
        ),
        body: ListView(
          children: [
            FormSection(
              header: '休憩時に何をしていましたか?',
              required: true,
              children: [
                TextFormField(
                  initialValue: _activity,
                  autocorrect: false,
                  decoration: const InputDecoration(
                    hintText: '自由記述',
                    border: InputBorder.none,
                  ),
                  onChanged: (v) => _activity = v,
                ),
              ],
            ),
            FormSection(
              children: [
                RatingRow(
                  title: '回復度合い',
                  required: true,
                  value: _recovery,
                  onChanged: (v) => setState(() => _recovery = v),
                  description: '1=全く回復しなかった　5=とても回復した',
                ),
              ],
            ),
            FormSection(
              header: '休憩時間',
              required: true,
              headerNote: _measuredSec != null ? '自動入力' : null,
              children: [
                TextFormField(
                  initialValue: _breakDuration,
                  autocorrect: false,
                  decoration: const InputDecoration(
                    hintText: '例: 10分',
                    border: InputBorder.none,
                  ),
                  onChanged: (v) => _breakDuration = v,
                ),
              ],
            ),
            FormSection(
              children: [
                FilledButton(
                  onPressed: _isSending ? null : _submit,
                  child: _isSending
                      ? const SizedBox(
                          width: 20,
                          height: 20,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Text('送信'),
                ),
              ],
            ),
            const SizedBox(height: 24),
          ],
        ),
      ),
    );
  }
}
