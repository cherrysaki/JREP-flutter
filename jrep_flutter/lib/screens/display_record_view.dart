import 'dart:async';

import 'package:flutter/material.dart';

import '../app_prefs.dart';
import '../monitor/camera_monitor.dart';
import '../record_model.dart';
import 'after_work_survey_view.dart';
import 'widgets.dart';

/// 作業中画面（Swift: DisplayRecordView）
/// 10秒のカウントダウン後に計測と経過時間の計測を始め、90分で自動的に作業後アンケートへ進む。
/// Web ではこの画面に入るとカメラの集中モニターが自動で起動する。
/// 瞬きの校正が終わると、作業の邪魔にならないよう上部の経過時間バーだけを表示する。
class DisplayRecordView extends StatefulWidget {
  final SessionContext session;
  const DisplayRecordView({super.key, required this.session});

  @override
  State<DisplayRecordView> createState() => _DisplayRecordViewState();
}

class _DisplayRecordViewState extends State<DisplayRecordView> {
  /// 計測開始前のカウントダウン（秒）
  static const _countdownSec = 10;

  // 最大作業時間（秒）90分
  static const _maxWorkSeconds = 5400;

  DateTime? _startDate; // null の間はカウントダウン中
  Duration _elapsed = Duration.zero;
  Timer? _timer;
  Timer? _countdownTimer;
  int _countdownLeft = _countdownSec;

  bool _hasAutoNavigated = false;
  bool _monitorActive = false;

  /// true の間は経過時間バーだけを表示する（計測は裏で続ける）
  bool _focusMode = false;

  @override
  void initState() {
    super.initState();
    debugPrint('被験者ID${AppPrefs.subjectId}');
    if (CameraMonitor.isSupported) {
      _startMonitor();
    } else {
      _startLocalCountdown();
    }
  }

  // カメラの集中モニターを起動する。カウントダウンは monitor.js がカメラ映像の上に表示し、
  // 計測が始まった時点で onMeasureStart が呼ばれる。判定結果は focusFlag に書き込む。
  Future<void> _startMonitor() async {
    _monitorActive = true;
    final subjectId = AppPrefs.subjectId;
    await CameraMonitor.start(
      subjectId: subjectId,
      countdownSec: _countdownSec,
      onMeasureStart: () {
        if (mounted) _startWorkTimer();
      },
      onCalibrated: () {
        if (mounted) _setFocusMode(true);
      },
      onFocusStatus: (isFocused, isFinal) {
        FirestoreViewModel.saveFocusFlag(
          subjectId: subjectId,
          isFocused: isFocused,
          timestamp: DateTime.now(),
        ).catchError((Object e) => debugPrint('focusFlag write error: $e'));
      },
    );
  }

  // カメラが無い環境向け：画面上でカウントダウンしてから開始する
  void _startLocalCountdown() {
    _countdownTimer = Timer.periodic(const Duration(seconds: 1), (t) {
      if (!mounted) return;
      setState(() => _countdownLeft--);
      if (_countdownLeft <= 0) {
        t.cancel();
        _startWorkTimer();
        _setFocusMode(true);
      }
    });
  }

  void _setFocusMode(bool on) {
    setState(() => _focusMode = on);
    CameraMonitor.setMinimal(on);
  }

  // 作業時間の計測を始める（再読み込み時は保存済みの開始時刻から続ける）
  void _startWorkTimer() {
    if (_startDate != null || _hasAutoNavigated) return;
    final saved = AppPrefs.workStartedAt;
    final start = saved > 0
        ? DateTime.fromMillisecondsSinceEpoch((saved * 1000).round())
        : DateTime.now();
    if (saved <= 0) {
      AppPrefs.workStartedAt = start.millisecondsSinceEpoch / 1000.0;
    }
    setState(() {
      _startDate = start;
      _elapsed = DateTime.now().difference(start);
    });
    _timer?.cancel();
    _timer = Timer.periodic(const Duration(seconds: 1), (_) {
      if (!mounted) return;
      setState(() => _elapsed = DateTime.now().difference(start));
      if (_elapsed.inSeconds >= _maxWorkSeconds && !_hasAutoNavigated) {
        _hasAutoNavigated = true;
        _goToAfterWorkSurvey();
      }
    });
  }

  // 作業終了時：タイマーとカメラを止める（停止時に最終データを送信する）
  void _stopMonitor() {
    _timer?.cancel();
    _timer = null;
    _countdownTimer?.cancel();
    _countdownTimer = null;
    if (!_monitorActive) return;
    _monitorActive = false;
    unawaited(CameraMonitor.stop());
  }

  @override
  void dispose() {
    _stopMonitor();
    super.dispose();
  }

  Future<void> _confirmEnd() async {
    final confirmed = await showConfirmDialog(
      context,
      title: '作業を終了しますか？',
      message: '作業後アンケートに進みます。',
      confirmLabel: '終了する',
      destructive: true,
    );
    if (!confirmed || !mounted) return;
    _hasAutoNavigated = true;
    _goToAfterWorkSurvey();
  }

  void _goToAfterWorkSurvey() {
    if (!mounted) return;
    _stopMonitor();
    AppPrefs.currentScreen = AppScreen.afterWorkSurvey.rawValue;
    Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => AfterWorkSurveyView(
          vm: AfterWorkSurveyViewModel(
            count: AppPrefs.afterBreakSurveyCount,
            session: widget.session,
          ),
          session: widget.session,
        ),
      ),
    );
  }

  String _formatTime(Duration d) {
    final minutes = d.inSeconds ~/ 60;
    final seconds = d.inSeconds % 60;
    return '${minutes.toString().padLeft(2, '0')}:${seconds.toString().padLeft(2, '0')}';
  }

  // 上部の1行ステータス（計測開始前・カメラ確認中に表示）
  Widget _statusBar(BuildContext context) {
    final secondary = Theme.of(context).colorScheme.onSurfaceVariant;
    final started = _startDate != null;
    final small = Theme.of(
      context,
    ).textTheme.bodySmall?.copyWith(color: secondary);
    return Card(
      margin: EdgeInsets.zero,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
        child: Row(
          children: [
            Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(
                  '経過時間',
                  style: small?.copyWith(fontWeight: FontWeight.bold),
                ),
                Text(
                  started ? _formatTime(_elapsed) : '--:--',
                  style: const TextStyle(
                    fontSize: 26,
                    fontWeight: FontWeight.w600,
                    fontFeatures: [FontFeature.tabularFigures()],
                  ),
                ),
              ],
            ),
            const SizedBox(width: 16),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisSize: MainAxisSize.min,
                children: [
                  LinearProgressIndicator(
                    value: started
                        ? (_elapsed.inSeconds / _maxWorkSeconds).clamp(0.0, 1.0)
                        : 0,
                  ),
                  const SizedBox(height: 6),
                  Text(
                    started
                        ? '瞬きの校正が終わると、経過時間だけの表示に切り替わります。'
                        : 'まもなく計測を開始します。マスクを外し、顔がカメラに映るようにしてください。',
                    style: small,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                  ),
                ],
              ),
            ),
            const SizedBox(width: 8),
            if (started)
              IconButton(
                tooltip: '経過時間だけの表示に戻す',
                icon: const Icon(Icons.visibility_off_outlined, size: 20),
                color: secondary,
                onPressed: () => _setFocusMode(true),
              ),
            Text('ID: ${AppPrefs.subjectId}', style: small),
          ],
        ),
      ),
    );
  }

  // 経過時間だけの表示。中央に経過時間、その下に進み具合のバー
  Widget _focusView(BuildContext context) {
    final secondary = Theme.of(context).colorScheme.onSurfaceVariant;
    return Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 520),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                '経過時間',
                style: TextStyle(color: secondary, fontWeight: FontWeight.bold),
              ),
              const SizedBox(height: 4),
              Text(
                _startDate != null ? _formatTime(_elapsed) : '--:--',
                style: const TextStyle(
                  fontSize: 72,
                  fontWeight: FontWeight.w600,
                  fontFeatures: [FontFeature.tabularFigures()],
                ),
              ),
              const SizedBox(height: 16),
              LinearProgressIndicator(
                value: _startDate != null
                    ? (_elapsed.inSeconds / _maxWorkSeconds).clamp(0.0, 1.0)
                    : 0,
                minHeight: 6,
                borderRadius: BorderRadius.circular(3),
              ),
              const SizedBox(height: 32),
              Row(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  TextButton.icon(
                    onPressed: () => _setFocusMode(false),
                    icon: const Icon(Icons.videocam_outlined, size: 18),
                    label: const Text('カメラを確認'),
                    style: TextButton.styleFrom(foregroundColor: secondary),
                  ),
                  const SizedBox(width: 8),
                  TextButton(
                    onPressed: _confirmEnd,
                    style: TextButton.styleFrom(foregroundColor: secondary),
                    child: const Text('終了'),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }

  // カメラが無い環境のカウントダウン表示
  Widget _localCountdown(BuildContext context) {
    final secondary = Theme.of(context).colorScheme.onSurfaceVariant;
    if (_startDate != null) {
      return Center(
        child: Text('集中状態を監視中…', style: TextStyle(color: secondary)),
      );
    }
    return Center(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(
            '計測開始まで',
            style: TextStyle(color: secondary, fontWeight: FontWeight.bold),
          ),
          Text(
            '$_countdownLeft',
            style: const TextStyle(fontSize: 72, fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 8),
          const Padding(
            padding: EdgeInsets.symmetric(horizontal: 24),
            child: Text(
              'マスクや帽子は外し、顔全体がカメラに映るようにしてください。',
              textAlign: TextAlign.center,
            ),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final secondary = Theme.of(context).colorScheme.onSurfaceVariant;
    final withCamera = CameraMonitor.isSupported;

    return PopScope(
      canPop: false,
      child: Scaffold(
        appBar: _focusMode
            ? null
            : AppBar(
                title: const Text('作業'),
                centerTitle: true,
                automaticallyImplyLeading: false,
                toolbarHeight: 44,
              ),
        body: GradientBackground(
          child: SafeArea(
            child: Stack(
              children: [
                Column(
                  children: [
                    if (!_focusMode) ...[
                      const SizedBox(height: 6),
                      Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 8),
                        child: _statusBar(context),
                      ),
                      const SizedBox(height: 6),
                    ],
                    // カメラの集中モニター（web/monitor/monitor.js）
                    // 経過時間だけの表示中も計測を続けるため、ビューは残したまま monitor.js 側で隠す
                    Expanded(
                      key: const ValueKey('camera-monitor'),
                      child: Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 4),
                        child: withCamera
                            ? CameraMonitor.view()
                            : (_focusMode
                                  ? const SizedBox.expand()
                                  : _localCountdown(context)),
                      ),
                    ),
                    if (!_focusMode) ...[
                      const SizedBox(height: 6),
                      // 操作ボタン
                      Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 16),
                        child: Row(
                          children: [
                            Expanded(
                              child: Text(
                                '指示がある時以外は押さないでください。',
                                style: Theme.of(context).textTheme.bodySmall
                                    ?.copyWith(color: secondary),
                              ),
                            ),
                            FilledButton(
                              onPressed: _confirmEnd,
                              style: FilledButton.styleFrom(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 28,
                                  vertical: 12,
                                ),
                              ),
                              child: const Text(
                                '終了する',
                                style: TextStyle(
                                  fontSize: 16,
                                  fontWeight: FontWeight.bold,
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(height: 8),
                    ],
                  ],
                ),
                // 経過時間だけの表示（画面中央に時間、その下にバー）
                if (_focusMode) Positioned.fill(child: _focusView(context)),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
