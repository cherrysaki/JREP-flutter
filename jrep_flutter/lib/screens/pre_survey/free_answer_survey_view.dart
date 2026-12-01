import 'package:flutter/material.dart';

import '../../record_model.dart';
import '../widgets.dart';
import 'submit_questionnaire.dart';

/// 事前アンケート：自由記述（Swift: FreeAnswerSurveyView）
class FreeAnswerSurveyView extends StatefulWidget {
  final QuestionnaireViewModel vm;
  const FreeAnswerSurveyView({super.key, required this.vm});

  @override
  State<FreeAnswerSurveyView> createState() => _FreeAnswerSurveyViewState();
}

class _FreeAnswerSurveyViewState extends State<FreeAnswerSurveyView> {
  QuestionnaireViewModel get vm => widget.vm;

  bool _isSending = false;

  bool get _isInputValid =>
      vm.free.distraction.isNotEmpty && vm.free.breakStyle.isNotEmpty;

  Future<void> _onSubmit() async {
    if (!_isInputValid) {
      await showOkDialog(
        context,
        title: '入力に不足があります',
        message: '2つの質問でそれぞれ1つ以上選んでください。',
      );
      return;
    }
    final confirmed = await showConfirmDialog(
      context,
      title: '入力内容を送信しますか？',
      message: '送信後に編集できない場合があります。内容をご確認ください。',
      confirmLabel: '送信',
      destructive: true,
    );
    if (!confirmed || !mounted) return;

    setState(() => _isSending = true);
    await submitQuestionnaireAndStartWork(context, vm);
    if (mounted) setState(() => _isSending = false);
  }

  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: false,
      child: Scaffold(
        appBar: AppBar(
          title: const Text('事前アンケート'),
          centerTitle: true,
          automaticallyImplyLeading: false,
        ),
        body: ListView(
          children: [
            FormSection(
              header: '集中と休憩について',
              children: [
                MultiChoiceChips(
                  title: '今、集中を妨げていそうなもの',
                  options: SurveyOptions.distraction,
                  selected: vm.free.distraction,
                  exclusive: '特になし',
                  onChanged: (v) => setState(() => vm.free.distraction = v),
                  otherText: vm.free.distractionOther,
                  onOtherChanged: (v) => vm.free.distractionOther = v,
                ),
                MultiChoiceChips(
                  title: '効果があると感じる休憩の取り方',
                  options: SurveyOptions.breakStyle,
                  selected: vm.free.breakStyle,
                  onChanged: (v) => setState(() => vm.free.breakStyle = v),
                  otherText: vm.free.breakStyleOther,
                  onOtherChanged: (v) => vm.free.breakStyleOther = v,
                ),
              ],
            ),
            FormSection(
              footer: _isInputValid ? null : const Text('両方の設問でそれぞれ1つ以上選んでください。'),
              children: [
                FilledButton(
                  onPressed: _isSending ? null : _onSubmit,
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
