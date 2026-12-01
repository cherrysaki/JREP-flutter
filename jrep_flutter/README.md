# jrep_flutter（Web アプリ）

実験の流れ（被験者登録 → 事前アンケート → 作業（カメラで集中度を計測） → 作業後アンケート → 休憩 → …）を行う Flutter アプリです。
Web 版は https://jrep-app.vercel.app にデプロイしています。

| パス | 内容 |
|---|---|
| `lib/main.dart` | 起動・保存された画面の復元 |
| `lib/app_prefs.dart` | ブラウザに保存する状態（途中で閉じた古いセッションの破棄もここ） |
| `lib/screens/` | 各画面（アンケート・作業中・休憩） |
| `lib/record_model.dart` | Firestore / スプレッドシートへの記録 |
| `lib/monitor/` | ブラウザ版集中モニター（`web/monitor/`）の呼び出し |
| `web/monitor/monitor.js` | カメラ計測・画面（`../python/` の移植） |
| `web/monitor/concentration.js` | 集中スコアの計算（`../python/jrep_monitor/concentration.py` と同じ） |

## 開発

```bash
flutter pub get
flutter run -d chrome
```

## デプロイ

```bash
./scripts/deploy_vercel.sh
```
