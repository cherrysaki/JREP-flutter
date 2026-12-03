import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../app_prefs.dart';
import '../record_model.dart';
import 'break_view.dart';
import 'home_view.dart';
import 'widgets.dart';

/// 作業後アンケート（Swift: AfterWorkSurveyView）
/// 送信後：1回目（count=0）は休憩へ、2回目（count=1）は実験終了→ホームへ。
class AfterWorkSurveyView extends StatefulWidget {
  final AfterWorkSurveyViewModel vm;
  final SessionContext session;
  const AfterWorkSurveyView({
    super.key,
    required this.vm,
    required this.session,
  });

  @override
  State<AfterWorkSurveyView> createState() => _AfterWorkSurveyViewState();
}

class _AfterWorkSurveyViewState extends State<AfterWorkSurveyView> {
  int? _concentration;
  int? _fatigue;
  int? _comfort;
  String _charCount = '';
  bool _isSending = false;

  Future<void> _submit() async {
    if (_concentration == null || _fatigue == null || _comfort == null) {
      await showOkDialog(
        context,
        title: '入力に不足があります',
        message: '集中度・疲労感・快適度をすべて選択してください。',
      );
      return;
    }
    setState(() => _isSending = true);
    try {
      widget.vm.concentration = _concentration;
      widget.vm.fatigue = _fatigue;
      widget.vm.comfort = _comfort;
      widget.vm.charCount = int.tryParse(_charCount.trim());

      await widget.vm.submit();

      final sendCount = widget.vm.count;
      AppPrefs.afterWorkSurveyCount = sendCount;
      if (!mounted) return;
      setState(() => _isSending = false);

      if (sendCount == 1) {
        // 2回目の作業後 → 終了アラートを表示してからホームへ
        await showOkDialog(
          context,
          title: '実験終了',
          message: 'お疲れ様でした。\n実験は終了です。',
        );
        if (!mounted) return;
        AppPrefs.currentScreen = AppScreen.home.rawValue;
        Navigator.of(context).pushAndRemoveUntil(
          MaterialPageRoute(builder: (_) => const HomeView()),
          (route) => false,
        );
      } else {
        // 1回目の作業後（count=0）→ 休憩へ
        AppPrefs.breakStartedAt =
            DateTime.now().millisecondsSinceEpoch / 1000.0;
        AppPrefs.workStartedAt = 0; // 作業タイマーをリセット
        AppPrefs.currentScreen = AppScreen.breakView.rawValue;
        Navigator.of(context).push(
          MaterialPageRoute(builder: (_) => BreakView(session: widget.session)),
        );
      }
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
          title: const Text('作業後アンケート'),
          centerTitle: true,
          automaticallyImplyLeading: false,
        ),
        body: ListView(
          children: [
            FormSection(
              header: '作業中の状態',
              children: [
                RatingRow(
                  title: '集中度',
                  required: true,
                  value: _concentration,
                  onChanged: (v) => setState(() => _concentration = v),
                  description: '1=全く集中できなかった　5=とても集中できた',
                ),
                RatingRow(
                  title: '疲労感',
                  required: true,
                  value: _fatigue,
                  onChanged: (v) => setState(() => _fatigue = v),
                  description: '1=とても疲れている　5=全く疲れていない',
                ),
                RatingRow(
                  title: '快適度',
                  required: true,
                  value: _comfort,
                  onChanged: (v) => setState(() => _comfort = v),
                  description: '1=とても不快だった　5=とても快適だった',
                ),
              ],
            ),
            FormSection(
              header: '進んだ文字数（任意）',
              children: [
                TextFormField(
                  initialValue: _charCount,
                  keyboardType: TextInputType.number,
                  inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                  decoration: const InputDecoration(
                    hintText: '例: 1200（わからなければ空欄で構いません）',
                    suffixText: '文字',
                    border: InputBorder.none,
                  ),
                  onChanged: (v) => _charCount = v,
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
