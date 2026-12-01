# JREP 集中度モニター

> ## ワークショップに参加する方へ
>
> **[python/README.md](python/README.md) を開いてください。**
> 自分の PC へのインストール、どのデータが何の身体情報か、集中度の判定の変え方がまとまっています。
> このページの以下は、システムを開発・運用する人向けの説明です。

カメラ映像から作業中の集中度を推定し、アンケートと合わせて記録する実験用システムです。

- Web アプリ: https://jrep-app.vercel.app

## フォルダ構成

```
.
├── python/                    集中度モニター（Python デスクトップ版）★ワークショップで使う
│   ├── README.md              使い方・ワークショップの手順
│   ├── run_monitor.py         起動スクリプト
│   ├── jrep_monitor/
│   │   ├── concentration.py   ★ 集中度の推定（ここを編集する）
│   │   ├── features.py        顔ランドマーク → 生データ（頭の向き・視線・目の開き）
│   │   ├── blink.py           瞬き検出
│   │   ├── vpg.py             脈波（心拍・推定血圧）
│   │   ├── app.py             画面（PyQt5）
│   │   ├── config.py          カメラ・送信先・通知などの設定
│   │   ├── notify.py          スプレッドシート送信・macOS 通知
│   │   └── landmarks/         顔ランドマーク・虹彩モデル
│   ├── models/                学習済みモデルの重み
│   └── tools/                 カメラなしで判定を試す・記録データに当て直す
│
├── jrep_flutter/              Web アプリ（Flutter）。実験の流れ（アンケート → 作業 → 休憩）
│   ├── lib/                   画面とデータ送信
│   ├── web/monitor/           ブラウザ版の集中モニター（python/ の移植）
│   │   ├── monitor.js         カメラ計測・画面
│   │   ├── concentration.js   集中スコアの計算（concentration.py の JavaScript 版）
│   │   └── dsp.js             脈波のフィルタ処理
│   └── scripts/deploy_vercel.sh  Vercel へのデプロイ
│
├── functions/                 Firebase Cloud Functions（スプレッドシート → Firestore 取り込み）
├── firebase.json, firestore.rules, firestore.indexes.json   Firebase の設定
```

## Python 版と Web 版の関係

どちらも同じ計算で集中スコア（0〜100 点）を出します。

| | Python 版 (`python/`) | Web 版 (`jrep_flutter/web/monitor/`) |
|---|---|---|
| 使う場面 | ワークショップ・研究用の詳細計測 | 被験者が実験で使う |
| 集中スコアの計算 | `jrep_monitor/concentration.py` | `concentration.js` |
| 生データの表示 | 画面右の「生データ」パネル | 「生データと集中スコアの内訳」 |

Python 版で良い判定ができたら、同じ変更を `concentration.js` に入れて再デプロイすると Web 版にも反映されます。

## どこを変えると何が変わるか

パスはリポジトリ直下から。Web アプリ（`jrep_flutter/`）を変えたら、最後にデプロイすると本番に反映されます。

### 集中度の判定

| 変えたいこと | ファイル | どこを |
|---|---|---|
| 計測しながら数字を試す | Python 版の画面右「数字を調整」タブ | 変えるとすぐ反映。「ファイルに保存」で `concentration.py` に書き戻す |
| 集中と判定する基準点（いまは 60 点） | `python/jrep_monitor/concentration.py`<br>`jrep_flutter/web/monitor/concentration.js` | `FOCUS_THRESHOLD` |
| 頭の向き・視線・眠気などをどれだけ重く見るか | 同上 | 冒頭の `○○_LIMIT`（小さいほど厳しい）と `○○_WEIGHT`（大きいほど重視） |
| 減点の計算そのもの・新しいルール（Python 版は保存するとすぐ反映） | 同上 | `compute_concentration_score` / `judge_focused`（JS は `computeConcentrationScore` / `judgeFocused`） |
| 判定に使う生データを増やす | `python/jrep_monitor/features.py` で計算 → `concentration.py` の `FocusFeatures` に追加 → `app.py` で値を渡す | 詳しくは [python/README.md](python/README.md) |
| 瞬きを数える時間幅・眠気や離席の判定秒数・通知のタイミング | Python: `python/jrep_monitor/config.py`<br>Web: `jrep_flutter/web/monitor/monitor.js` の冒頭 | `BLINK_WINDOW_SEC`、`ABSENCE_THRESHOLD_SEC`、`NOT_FOCUSED_NOTIFY_DELAY_SEC` など |

Python 版と Web 版は同じ式なので、片方を変えたらもう片方も同じように変えると判定がそろいます。

### 実験の流れ（Web アプリ）

| 変えたいこと | ファイル | どこを |
|---|---|---|
| 作業時間（いまは 90 分で自動終了） | `jrep_flutter/lib/screens/display_record_view.dart` | `_maxWorkSeconds`（秒） |
| 計測開始前のカウントダウン（10 秒） | 同上 | `_countdownSec` |
| 休憩時間（最大 20 分） | `jrep_flutter/lib/screens/break_view.dart` | `_maxBreakSeconds`（秒） |
| 作業 → 休憩 → 作業 の回数（いまは作業 2 回） | `jrep_flutter/lib/screens/after_work_survey_view.dart` | `if (sendCount == 1)`（作業後アンケートの何回目で終了するか） |
| 途中で閉じたときに続きから再開する／最初に戻す境目 | `jrep_flutter/lib/app_prefs.dart` | `_maxSessionSeconds`、`_graceSeconds` |

作業時間・休憩時間を変えたら、`app_prefs.dart` の `_maxWorkSeconds`・`_maxBreakSeconds` も同じ値にしてください。

### 事前アンケート

| 変えたいこと | ファイル | どこを |
|---|---|---|
| 選択肢（年齢の範囲、学年、不調の種類 など） | `jrep_flutter/lib/record_model.dart` | `SurveyOptions` |
| スプレッドシートに入る文字列の形（例「週3回・30分〜1時間」） | 同上 | `BasicInformation` などの `get` で始まる部分 |
| 設問の文言・並び・プルダウンか選択ボタンか | `jrep_flutter/lib/screens/pre_survey/` の各画面 | `build` の中 |
| 必須にする設問 | 同上 | `_isInputValid` |
| どの設問を初めての人だけ／その日の最初だけに聞くか | `jrep_flutter/lib/screens/pre_survey/basic_information_view.dart` | `if (vm.needsProfile)`（初めての人）・`if (vm.needsDaily)`（その日の最初）で囲まれた部分 |

聞くかどうかは、被験者 ID ごとの回答記録（Firestore の `subjects`）から自動で決まります。

### データの送り先

| データ | 保存先 | 送り先を変える場所 |
|---|---|---|
| 事前・作業後・休憩後アンケート | スプレッドシート「JREP」の `PreSurvey` / `AfterWorkSurvey` / `AfterBreakSurvey` タブ、Firestore の同名コレクション | `jrep_flutter/lib/monitor/camera_monitor.dart` の `kGasUrl` |
| 計測中の集中判定・顔・心拍（60 秒ごと） | スプレッドシートの `FocusStatus` / `Face` / `Vitals` タブ | Web: 同上 ／ Python: `python/jrep_monitor/config.py` の `GAS_URL` |
| Python 版の生データ | 手元の `python/logs/features_*.csv` | `python/jrep_monitor/config.py` の `LOG_DIR` |

スプレッドシートの列名は、アプリが送る項目名（`record_model.dart` の `postToGas({...})` のキー）と同じです。

## デプロイ（Web アプリ）

```bash
cd jrep_flutter
./scripts/deploy_vercel.sh
```
