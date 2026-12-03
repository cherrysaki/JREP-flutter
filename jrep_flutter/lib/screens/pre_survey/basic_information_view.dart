import 'package:flutter/material.dart';

import '../../app_prefs.dart';
import '../../record_model.dart';
import '../home_view.dart';
import '../widgets.dart';
import 'mental_pre_survey_view.dart';
import 'submit_questionnaire.dart';

/// 事前アンケート：基本情報（Swift: BasicInformationView）
class BasicInformationView extends StatefulWidget {
  final QuestionnaireViewModel vm;
  const BasicInformationView({super.key, required this.vm});

  @override
  State<BasicInformationView> createState() => _BasicInformationViewState();
}

class _BasicInformationViewState extends State<BasicInformationView> {
  QuestionnaireViewModel get vm => widget.vm;

  bool _isSending = false;

  // 必須チェック（年齢は初回のみ。睡眠時間・睡眠の質・飲酒は毎回）
  bool get _isInputValid =>
      (!vm.needsProfile || vm.basic.ageYears != null) &&
      vm.basic.sleepHours != null &&
      vm.basic.sleepQuality != null &&
      vm.basic.alcohol != null;

  String get _requiredMessage =>
      [if (vm.needsProfile) '年齢', '昨夜の睡眠時間', '睡眠の質（1〜5）', '昨日の飲酒'].join('・');

  Future<void> _onNext() async {
    if (!_isInputValid) {
      await showOkDialog(
        context,
        title: '入力に不足があります',
        message: '$_requiredMessageを選択してください。',
      );
      return;
    }
    if (vm.needsDaily) {
      // 続きのページ（心身の状態・集中と休憩）へ。送信は最後のページで行う。
      AppPrefs.currentScreen = AppScreen.mentalSurvey.rawValue;
      Navigator.of(
        context,
      ).push(MaterialPageRoute(builder: (_) => MentalPreSurveyView(vm: vm)));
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

  void _cancel() {
    AppPrefs.currentScreen = AppScreen.home.rawValue;
    Navigator.of(context).pushAndRemoveUntil(
      MaterialPageRoute(builder: (_) => const HomeView()),
      (route) => false,
    );
  }

  void _set(VoidCallback f) => setState(f);

  /// あり/なし ＋「ありの場合の内容（任意）」
  Widget _yesNoDetail({
    required String title,
    required bool? value,
    required ValueChanged<bool> onChanged,
    required String detail,
    required ValueChanged<String> onDetail,
    required String detailHint,
  }) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SingleChoiceChips(
          title: title,
          options: const ['なし', 'あり'],
          value: value == null ? null : (value ? 'あり' : 'なし'),
          onChanged: (v) => _set(() => onChanged(v == 'あり')),
        ),
        if (value == true)
          TextFormField(
            initialValue: detail,
            decoration: InputDecoration(labelText: detailHint),
            onChanged: onDetail,
          ),
      ],
    );
  }

  Widget _mealRow(String name) {
    final m = vm.basic.meals[name]!;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SingleChoiceChips(
          title: name,
          options: SurveyOptions.mealStatus,
          value: m.status,
          onChanged: (v) => _set(() => m.status = v),
        ),
        if (m.status == '食べた')
          DropdownRow<int>(
            title: '　食べた時刻',
            value: m.hour,
            options: SurveyOptions.hours,
            labelOf: (h) => '$h時頃',
            onChanged: (h) => _set(() => m.hour = h),
          ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final b = vm.basic;
    return PopScope(
      canPop: false,
      child: Scaffold(
        appBar: AppBar(
          title: const Text('事前アンケート'),
          centerTitle: true,
          automaticallyImplyLeading: false,
          leading: TextButton.icon(
            onPressed: _cancel,
            icon: const Icon(Icons.chevron_left),
            label: const Text('Cancel'),
          ),
          leadingWidth: 120,
        ),
        body: ListView(
          children: [
            if (vm.needsProfile) ...[
              FormSection(
                header: '基本情報',
                children: [
                  DropdownRow<int>(
                    title: '年齢',
                    required: true,
                    value: b.ageYears,
                    options: SurveyOptions.ages,
                    labelOf: (a) => '$a歳',
                    onChanged: (a) => _set(() => b.ageYears = a),
                  ),
                  DropdownRow<Gender>(
                    title: '性別',
                    value: b.gender,
                    options: Gender.values,
                    labelOf: (g) => g.label,
                    onChanged: (g) => _set(() => b.gender = g ?? b.gender),
                  ),
                  DropdownRow<Handedness>(
                    title: '利き手',
                    value: b.handedness,
                    options: Handedness.values,
                    labelOf: (h) => h.label,
                    onChanged: (h) =>
                        _set(() => b.handedness = h ?? b.handedness),
                  ),
                  DropdownRow<String>(
                    title: '学年・身分',
                    value: b.grade,
                    options: SurveyOptions.grades,
                    labelOf: (g) => g,
                    onChanged: (g) => _set(() => b.grade = g),
                  ),
                  TextFormField(
                    initialValue: b.affiliation,
                    decoration: const InputDecoration(
                      labelText: '学科・研究室（任意）',
                      hintText: '例：電気情報工学科、小川研究室',
                      border: InputBorder.none,
                    ),
                    onChanged: (v) => b.affiliation = v,
                  ),
                ],
              ),
              FormSection(
                header: '健康状態',
                children: [
                  _yesNoDetail(
                    title: '現在治療中の病気',
                    value: b.hasDisease,
                    onChanged: (v) => b.hasDisease = v,
                    detail: b.diseaseDetail,
                    onDetail: (v) => b.diseaseDetail = v,
                    detailHint: '病名（任意）',
                  ),
                  _yesNoDetail(
                    title: '服用中の薬',
                    value: b.takesMedication,
                    onChanged: (v) => b.takesMedication = v,
                    detail: b.medicationDetail,
                    onDetail: (v) => b.medicationDetail = v,
                    detailHint: '薬の名前（任意）',
                  ),
                ],
              ),
              FormSection(
                header: '生活習慣',
                children: [
                  DropdownRow<int>(
                    title: '運動の頻度',
                    value: b.exerciseDaysPerWeek,
                    options: SurveyOptions.exerciseDays,
                    labelOf: (d) => d == 0 ? 'していない' : '週$d回',
                    onChanged: (d) => _set(() => b.exerciseDaysPerWeek = d),
                  ),
                  if ((b.exerciseDaysPerWeek ?? 0) > 0)
                    DropdownRow<String>(
                      title: '1回あたりの時間',
                      value: b.exerciseMinutes,
                      options: SurveyOptions.exerciseMinutes,
                      labelOf: (m) => m,
                      onChanged: (m) => _set(() => b.exerciseMinutes = m),
                    ),
                  SingleChoiceChips(
                    title: '集中しやすい時間帯',
                    options: SurveyOptions.chronotypes,
                    value: b.chronotype,
                    onChanged: (v) => _set(() => b.chronotype = v),
                  ),
                ],
              ),
            ],
            // 睡眠・飲酒は前日の状態なので、同じ日の2回目以降も毎回聞く
            FormSection(
              header: '睡眠・飲酒',
              children: [
                DropdownRow<double>(
                  title: '昨夜の睡眠時間',
                  required: true,
                  value: b.sleepHours,
                  options: SurveyOptions.sleepHours,
                  labelOf: SurveyOptions.sleepLabel,
                  onChanged: (h) => _set(() => b.sleepHours = h),
                ),
                RatingRow(
                  title: '睡眠の質',
                  required: true,
                  value: b.sleepQuality,
                  onChanged: (v) => _set(() => b.sleepQuality = v),
                  description: '1=非常に悪い〜5=非常に良い',
                ),
                SingleChoiceChips(
                  title: '昨日の飲酒',
                  required: true,
                  options: SurveyOptions.alcohol,
                  value: b.alcohol,
                  onChanged: (v) => _set(() => b.alcohol = v),
                ),
              ],
            ),
            FormSection(
              header: '今日の食事',
              children: [
                for (final name in SurveyOptions.mealNames) _mealRow(name),
                SingleChoiceChips(
                  title: '間食',
                  options: const ['なし', 'あり'],
                  value: b.hadSnack == null
                      ? null
                      : (b.hadSnack! ? 'あり' : 'なし'),
                  onChanged: (v) => _set(() => b.hadSnack = v == 'あり'),
                ),
              ],
            ),
            FormSection(
              header: '今日のカフェイン',
              children: [
                DropdownRow<int>(
                  title: 'カフェイン飲料を飲んだ量',
                  value: b.caffeineCups,
                  options: SurveyOptions.caffeineCups,
                  labelOf: SurveyOptions.cupsLabel,
                  onChanged: (c) => _set(() => b.caffeineCups = c),
                ),
                if ((b.caffeineCups ?? 0) > 0) ...[
                  MultiChoiceChips(
                    title: '種類',
                    options: SurveyOptions.caffeineTypes,
                    selected: b.caffeineTypes,
                    onChanged: (s) => _set(() => b.caffeineTypes = s),
                  ),
                  DropdownRow<int>(
                    title: '最後に飲んだ時刻',
                    value: b.caffeineLastHour,
                    options: SurveyOptions.hours,
                    labelOf: (h) => '$h時頃',
                    onChanged: (h) => _set(() => b.caffeineLastHour = h),
                  ),
                ],
              ],
            ),
            FormSection(
              footer: _isInputValid || _requiredMessage.isEmpty
                  ? null
                  : Text('$_requiredMessageを選択してください。'),
              children: [
                FilledButton(
                  onPressed: _isSending ? null : _onNext,
                  child: _isSending
                      ? const SizedBox(
                          width: 20,
                          height: 20,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : Text(vm.needsDaily ? '次へ' : '送信して作業を開始'),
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
