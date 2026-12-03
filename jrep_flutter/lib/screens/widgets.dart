import 'package:flutter/material.dart';

/// 必須の設問に付ける赤い ＊（Google フォームと同じ）
const requiredMarkSpan = TextSpan(
  text: ' *',
  style: TextStyle(color: Color(0xFFD93025), fontWeight: FontWeight.bold),
);

/// 設問名。required のときは後ろに赤い ＊ を付ける
Text questionLabel(String text, {bool required = false, TextStyle? style}) =>
    Text.rich(
      TextSpan(
        style: style,
        children: [
          TextSpan(text: text),
          if (required) requiredMarkSpan,
        ],
      ),
    );

/// SwiftUI の Form Section 風のグループ表示
class FormSection extends StatelessWidget {
  final String? header;

  /// 見出しの右に小さく添える補足（例：「自動入力」）
  final String? headerNote;
  final bool required;
  final Widget? footer;
  final List<Widget> children;

  const FormSection({
    super.key,
    this.header,
    this.headerNote,
    this.required = false,
    this.footer,
    required this.children,
  });

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (header != null)
            Padding(
              padding: const EdgeInsets.only(left: 8, bottom: 6),
              child: Text.rich(
                TextSpan(
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                    color: Theme.of(context).colorScheme.onSurfaceVariant,
                  ),
                  children: [
                    TextSpan(text: header!),
                    if (required) requiredMarkSpan,
                    if (headerNote != null)
                      TextSpan(
                        text: '　$headerNote',
                        style: TextStyle(
                          color: Theme.of(context).colorScheme.primary,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                  ],
                ),
              ),
            ),
          Card(
            margin: EdgeInsets.zero,
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  for (var i = 0; i < children.length; i++) ...[
                    if (i > 0) const Divider(height: 1),
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 8),
                      child: children[i],
                    ),
                  ],
                ],
              ),
            ),
          ),
          if (footer != null)
            Padding(
              padding: const EdgeInsets.only(left: 8, top: 6),
              child: DefaultTextStyle(
                style: Theme.of(context).textTheme.bodySmall!.copyWith(
                  color: Theme.of(context).colorScheme.onSurfaceVariant,
                ),
                child: footer!,
              ),
            ),
        ],
      ),
    );
  }
}

/// 1〜5 のセグメント選択（SwiftUI の segmented Picker 相当）
/// value が null のときは何も選択されていない状態で表示する。
class SegmentedRating extends StatelessWidget {
  final int? value;
  final ValueChanged<int> onChanged;
  final String Function(int)? labelBuilder;

  const SegmentedRating({
    super.key,
    required this.value,
    required this.onChanged,
    this.labelBuilder,
  });

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: double.infinity,
      child: SegmentedButton<int>(
        segments: [
          for (var v = 1; v <= 5; v++)
            ButtonSegment(
              value: v,
              label: Text(
                labelBuilder?.call(v) ?? '$v',
                textAlign: TextAlign.center,
                style: const TextStyle(fontSize: 12),
              ),
            ),
        ],
        selected: value == null ? <int>{} : {value!},
        emptySelectionAllowed: true,
        showSelectedIcon: false,
        onSelectionChanged: (selection) {
          // 選択済みの項目を再タップしても未選択には戻さない
          if (selection.isNotEmpty) onChanged(selection.first);
        },
      ),
    );
  }
}

/// タイトル + 現在値 + セグメント + 説明の評価行
/// （MentalPreSurveyView の ratingRow / 睡眠の質の行に相当）
class RatingRow extends StatelessWidget {
  final String title;
  final int? value;
  final ValueChanged<int> onChanged;
  final String description;
  final String Function(int)? labelBuilder;
  final bool required;

  const RatingRow({
    super.key,
    required this.title,
    required this.value,
    required this.onChanged,
    required this.description,
    this.labelBuilder,
    this.required = false,
  });

  @override
  Widget build(BuildContext context) {
    final secondary = Theme.of(context).colorScheme.onSurfaceVariant;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Expanded(child: questionLabel(title, required: required)),
            Text(
              value == null ? '未選択' : '$value / 5',
              style: TextStyle(color: secondary, fontFeatures: const []),
            ),
          ],
        ),
        const SizedBox(height: 8),
        SegmentedRating(
          value: value,
          onChanged: onChanged,
          labelBuilder: labelBuilder,
        ),
        const SizedBox(height: 4),
        Text(
          description,
          style: Theme.of(
            context,
          ).textTheme.bodySmall?.copyWith(color: secondary),
        ),
      ],
    );
  }
}

/// 設問の見出し（太字）＋補足
class QuestionTitle extends StatelessWidget {
  final String title;
  final String? note;
  final bool required;
  const QuestionTitle(
    this.title, {
    super.key,
    this.note,
    this.required = false,
  });

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 6),
      child: Text.rich(
        TextSpan(
          children: [
            TextSpan(
              text: title,
              style: const TextStyle(fontWeight: FontWeight.w600),
            ),
            if (required) requiredMarkSpan,
            if (note != null)
              TextSpan(
                text: '  $note',
                style: Theme.of(context).textTheme.bodySmall?.copyWith(
                  color: Theme.of(context).colorScheme.onSurfaceVariant,
                ),
              ),
          ],
        ),
      ),
    );
  }
}

/// 左に設問、右にプルダウン（未選択のときは「選択してください」）
class DropdownRow<T> extends StatelessWidget {
  final String title;
  final T? value;
  final List<T> options;
  final String Function(T) labelOf;
  final ValueChanged<T?> onChanged;
  final bool required;

  const DropdownRow({
    super.key,
    required this.title,
    required this.value,
    required this.options,
    required this.labelOf,
    required this.onChanged,
    this.required = false,
  });

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        Expanded(child: questionLabel(title, required: required)),
        DropdownButton<T>(
          value: value,
          hint: const Text('選択してください'),
          menuMaxHeight: 360,
          items: [
            for (final o in options)
              DropdownMenuItem<T>(value: o, child: Text(labelOf(o))),
          ],
          onChanged: onChanged,
        ),
      ],
    );
  }
}

/// ボタンから1つ選ぶ
class SingleChoiceChips extends StatelessWidget {
  final String title;
  final String? note;
  final List<String> options;
  final String? value;
  final ValueChanged<String> onChanged;
  final bool required;

  const SingleChoiceChips({
    super.key,
    required this.title,
    this.note,
    required this.options,
    required this.value,
    required this.onChanged,
    this.required = false,
  });

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        QuestionTitle(title, note: note, required: required),
        Wrap(
          spacing: 8,
          runSpacing: 4,
          children: [
            for (final o in options)
              ChoiceChip(
                label: Text(o),
                selected: value == o,
                onSelected: (_) => onChanged(o),
              ),
          ],
        ),
      ],
    );
  }
}

/// ボタンから複数選ぶ。「その他」を選ぶと短い記入欄が出る。
/// [exclusive]（「なし」「特になし」など）を選ぶと他の選択は外れる。
class MultiChoiceChips extends StatelessWidget {
  final String title;
  final String? note;
  final List<String> options;
  final Set<String> selected;
  final ValueChanged<Set<String>> onChanged;
  final String? exclusive;
  final String otherLabel;
  final String otherText;
  final ValueChanged<String>? onOtherChanged;

  const MultiChoiceChips({
    super.key,
    required this.title,
    this.note = '（複数選択可）',
    required this.options,
    required this.selected,
    required this.onChanged,
    this.exclusive,
    this.otherLabel = 'その他',
    this.otherText = '',
    this.onOtherChanged,
  });

  void _toggle(String o, bool on) {
    final next = {...selected};
    if (on) {
      if (o == exclusive) {
        next.clear();
      } else if (exclusive != null) {
        next.remove(exclusive);
      }
      next.add(o);
    } else {
      next.remove(o);
    }
    onChanged(next);
  }

  @override
  Widget build(BuildContext context) {
    final showOther = onOtherChanged != null && selected.contains(otherLabel);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        QuestionTitle(title, note: note),
        Wrap(
          spacing: 8,
          runSpacing: 4,
          children: [
            for (final o in options)
              FilterChip(
                label: Text(o),
                selected: selected.contains(o),
                onSelected: (on) => _toggle(o, on),
              ),
          ],
        ),
        if (showOther)
          TextFormField(
            initialValue: otherText,
            decoration: const InputDecoration(labelText: 'その他の内容（短く）'),
            onChanged: onOtherChanged,
          ),
      ],
    );
  }
}

/// 背景グラデーション（HomeView などの LinearGradient 相当）
class GradientBackground extends StatelessWidget {
  final Widget child;
  const GradientBackground({super.key, required this.child});

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      decoration: BoxDecoration(
        gradient: LinearGradient(
          colors: [scheme.surface, scheme.surfaceContainerHighest],
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
        ),
      ),
      child: child,
    );
  }
}

/// 確認ダイアログ（SwiftUI の alert 2ボタン相当）。確定時 true を返す。
Future<bool> showConfirmDialog(
  BuildContext context, {
  required String title,
  String? message,
  String confirmLabel = 'OK',
  bool destructive = false,
}) async {
  final result = await showDialog<bool>(
    context: context,
    builder: (context) => AlertDialog(
      title: Text(title),
      content: message != null ? Text(message) : null,
      actions: [
        TextButton(
          onPressed: () => Navigator.of(context).pop(false),
          child: const Text('キャンセル'),
        ),
        TextButton(
          onPressed: () => Navigator.of(context).pop(true),
          child: Text(
            confirmLabel,
            style: destructive ? const TextStyle(color: Colors.red) : null,
          ),
        ),
      ],
    ),
  );
  return result ?? false;
}

/// OKのみのアラート
Future<void> showOkDialog(
  BuildContext context, {
  required String title,
  String? message,
}) async {
  await showDialog<void>(
    context: context,
    builder: (context) => AlertDialog(
      title: Text(title),
      content: message != null ? Text(message) : null,
      actions: [
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('OK'),
        ),
      ],
    ),
  );
}
