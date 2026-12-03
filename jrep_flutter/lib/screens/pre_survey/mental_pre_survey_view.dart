import 'package:flutter/material.dart';

import '../../app_prefs.dart';
import '../../record_model.dart';
import '../widgets.dart';
import 'free_answer_survey_view.dart';

/// 事前アンケート：心身の状態（Swift: MentalPreSurveyView）
class MentalPreSurveyView extends StatefulWidget {
  final QuestionnaireViewModel vm;
  const MentalPreSurveyView({super.key, required this.vm});

  @override
  State<MentalPreSurveyView> createState() => _MentalPreSurveyViewState();
}

class _MentalPreSurveyViewState extends State<MentalPreSurveyView> {
  QuestionnaireViewModel get vm => widget.vm;

  static const _conditionDesc = '1=非常に悪い　5=非常に良い';
  // どの項目も「5=良い状態」にそろえる（感じる項目は感じないほど5）
  static const _degreeDesc = '1=非常に感じる　5=全く感じない';

  Future<void> _onNext() async {
    if (!vm.mental.isComplete) {
      await showOkDialog(
        context,
        title: '入力に不足があります',
        message: '心身の状態の5項目すべてを1〜5で選択してください。',
      );
      return;
    }
    AppPrefs.currentScreen = AppScreen.freeSurvey.rawValue;
    Navigator.of(
      context,
    ).push(MaterialPageRoute(builder: (_) => FreeAnswerSurveyView(vm: vm)));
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
              header: '今の心身の状態（どの項目も 5 が良い状態です）',
              children: [
                RatingRow(
                  title: '現在の体調',
                  required: true,
                  value: vm.mental.physicalCondition,
                  onChanged: (v) =>
                      setState(() => vm.mental.physicalCondition = v),
                  description: _conditionDesc,
                ),
                RatingRow(
                  title: '睡眠不足感',
                  required: true,
                  value: vm.mental.sleepInsufficiency,
                  onChanged: (v) =>
                      setState(() => vm.mental.sleepInsufficiency = v),
                  description: _degreeDesc,
                ),
                RatingRow(
                  title: 'ストレス状態',
                  required: true,
                  value: vm.mental.stressLevel,
                  onChanged: (v) => setState(() => vm.mental.stressLevel = v),
                  description: _degreeDesc,
                ),
                RatingRow(
                  title: '疲労自覚度',
                  required: true,
                  value: vm.mental.fatigueAwareness,
                  onChanged: (v) =>
                      setState(() => vm.mental.fatigueAwareness = v),
                  description: _degreeDesc,
                ),
                RatingRow(
                  title: '眼精疲労の程度',
                  required: true,
                  value: vm.mental.eyeStrain,
                  onChanged: (v) => setState(() => vm.mental.eyeStrain = v),
                  description: _degreeDesc,
                ),
              ],
            ),
            FormSection(
              children: [
                MultiChoiceChips(
                  title: '今ある体の不調',
                  options: SurveyOptions.discomfort,
                  selected: vm.mental.discomfort,
                  exclusive: 'なし',
                  onChanged: (v) => setState(() => vm.mental.discomfort = v),
                  otherText: vm.mental.discomfortOther,
                  onOtherChanged: (v) => vm.mental.discomfortOther = v,
                ),
              ],
            ),
            FormSection(
              footer: vm.mental.isComplete
                  ? null
                  : const Text('5項目すべてを選択してください。'),
              children: [
                FilledButton(onPressed: _onNext, child: const Text('次へ')),
              ],
            ),
            const SizedBox(height: 24),
          ],
        ),
      ),
    );
  }
}
