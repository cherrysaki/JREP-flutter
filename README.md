# JREP 集中度モニター

カメラ映像から作業中の集中度を推定し、アンケートと合わせて記録する実験用システムです。

- Web アプリ: https://jrep-app.vercel.app
- **ワークショップ（集中度を推定する関数を作る）は [python/README.md](python/README.md) から始めてください。**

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

## デプロイ（Web アプリ）

```bash
cd jrep_flutter
./scripts/deploy_vercel.sh
```
