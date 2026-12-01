# 集中度モニター（Python 版）とワークショップの手順

カメラで顔を撮り、頭の向き・視線・目の開き・瞬きなどの**生データ**から
**集中スコア（0〜100 点）**を出して「集中している / いない」を判定するアプリです。

ワークショップでは、グループごとに「どうすれば集中をうまく判定できるか」を考え、
[`jrep_monitor/concentration.py`](jrep_monitor/concentration.py) を書き換えて実装します。
**触るのは基本的にこの 1 ファイルだけです。**

---

## 1. セットアップ

Python **3.9〜3.12** が必要です（mediapipe が 3.13 に未対応のため）。

```bash
cd python
python3.11 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

動くか確かめる（カメラは使いません）:

```bash
python tools/try_concentration.py
```

場面ごとのスコアが表示されれば OK です。

## 2. 起動

```bash
python run_monitor.py --no-gas
```

- `--no-gas` を付けると、実験用のスプレッドシートにデータを送りません。**ワークショップでは必ず付けてください。**
- カメラが違うものになるときは `--camera 0` のように番号を指定します。
- macOS で初回はカメラの許可を求められます（ターミナルにカメラを許可）。

起動したら「被験者ID」に自分の名前などを入れて **▶ 計測開始** を押します。
最初に瞬きの校正があります（3 秒目を開けて待つ → ゆっくり 1 回まばたき）。

## 3. 画面の見方

画面右端の **「生データ」パネル** に、判定に使っている値がリアルタイムで出ます。
その下の **「減点の内訳」** で、どの項目で何点引かれたかがわかります。

| 生データ（`FocusFeatures`） | 意味 | 正面を見て作業しているときの目安 | こうすると変わる |
|---|---|---|---|
| `yaw` | 頭の左右の向き（度） | 0 付近 | 横を向く |
| `pitch` | 頭の上下の向き（度） | 0〜10 付近 | うつむく・見上げる |
| `roll` | 首のかしげ（度） | 0 付近 | 首をかしげる |
| `yaw_std`, `pitch_std` | 頭の揺れ（直近 5 フレームのばらつき） | 1 未満 | キョロキョロする |
| `gaze_x` | 視線の左右（黒目の位置） | 0.5 付近 | 目だけ左右を見る |
| `gaze_y` | 視線の上下 | 0.45 付近 | 目だけ上下を見る |
| `gaze_x_std`, `gaze_y_std` | 視線の揺れ | 0.05 未満 | 目をきょろきょろ動かす |
| `ear` | 目の開き（縦 ÷ 横） | 0.25〜0.35 | 目を細める・眠そうにする |
| `blink_rate_per_min` | 直近 60 秒の瞬き回数 | 10〜20 | 瞬きを増やす・止める |
| `drowsy_ratio` | 直近 30 秒で目が細かった割合（0〜1） | 0 | 目を細めたままにする |
| `face_x`, `face_y` | 顔の位置（−1〜＋1、中央が 0） | 0 付近 | 画面の端に寄る |
| `face_area_ratio` | 顔が画面に占める割合 | 0.1〜0.2 | 画面に近づく・離れる |
| `seated_percentage` | 計測開始からの着席率（%） | 100 | 席を外す |
| `elapsed_sec` | 計測開始からの経過秒（画面には出ない） | — | 時間がたつ |

目安は人やカメラの位置で変わります。**まず自分の値を観察するのが第一歩です。**

計測中の生データは `logs/features_<ID>_<日時>.csv` に 0.5 秒ごとに記録されます。

## 4. いまの判定のしくみ

`concentration.py` の `compute_concentration_score` は **100 点からの減点方式** です。

```
減点 = min(ズレ / LIMIT, 1) × WEIGHT
スコア = 100 − (頭の向き + 頭の揺れ + 視線の位置 + 視線の揺れ + 眠気 + 目の開き + 瞬き)
```

- `LIMIT` … このズレで減点が最大になる。**小さくすると厳しくなる**
- `WEIGHT` … 減点の最大値。**大きくするとその項目を重視する**

そして `judge_focused` が「スコア ≥ `FOCUS_THRESHOLD`（60）なら集中」と判定します。

## 5. ワークショップの進め方

### Step 1　生データを観察する（〜15 分）

アプリを起動して、次のような動きをしたときに **どの値がどう動くか** をメモします。

- 正面の画面を見て作業する
- スマホを見る（うつむく）
- 隣の人と話す（横を向く）
- ぼーっとする／眠そうにする
- 画面に顔を近づける

> 「よそ見をしているのに 集中 と出る」「真剣なのに 非集中 になる」場面を見つけたら、それが改善のヒントです。

### Step 2　数字を変えてみる（ブレスト）

`concentration.py` の上の方、**「調整できる数字」** を変えます。

```python
FOCUS_THRESHOLD = 60                       # 例: 70 にすると判定が厳しくなる
HEAD_YAW_LIMIT, HEAD_YAW_WEIGHT = 30.0, 16 # 例: 20.0, 30 にすると横を向いたときに大きく減点
```

保存してアプリを再起動すると反映されます。

### Step 3　計算そのものを変える（実装）

数字だけで足りなければ、関数の中身を書き換えます。例:

```python
# 例1: 顔が近すぎるときも減点する（compute_concentration_score の中に追加）
penalties["顔が近い"] = 15 if f.face_area_ratio > 0.25 else 0.0

# 例2: 眠気が強いときはスコアに関係なく非集中（judge_focused の中）
if f is not None and f.drowsy_ratio > 0.5:
    return False

# 例3: 計測開始から時間がたつほど少しずつ厳しくする
penalties["疲れ"] = min(f.elapsed_sec / 3600, 1.0) * 10
```

- `penalties` に入れた項目は、画面の「減点の内訳」にそのまま表示されます。
- 関数にエラーがあってもアプリは止まらず、ターミナルにエラーが表示されます。
- 時間の流れを使いたいときは、ファイルの上の方で `from collections import deque` を書き、
  関数の外に `history = deque(maxlen=300)` のような変数を置いて値をためていけます（30 回/秒で呼ばれます）。

### Step 4　記録したデータで比べる

計測し直さなくても、記録した生データに **今の判定関数を当て直せます**。

```bash
python tools/rescore_csv.py logs/features_alice_20261201_130000.csv
```

```
features_alice_20261201_130000.csv  (1200 行)
  平均スコア   記録時  82.1  →  今の判定  71.4
  集中の割合   記録時  95.0%  →  今の判定  68.3%
  判定が変わった行: 320 / 1200
```

`--out logs/rescored.csv` を付けると、1 行ごとの新しいスコアと減点の内訳を CSV に書き出します
（Excel やスプレッドシートでグラフにできます）。

「スマホを見ていた時間」など、どの時間帯に何をしていたかをメモしておくと、
判定が合っているかを確かめやすくなります。

### Step 5　発表

- どの生データに注目したか、なぜか
- 数字や計算をどう変えたか
- 変える前と後で、判定がどう変わったか（`rescore_csv.py` の結果）

## 6. ファイルの役割

| ファイル | 内容 | ワークショップで |
|---|---|---|
| `jrep_monitor/concentration.py` | 生データ → 集中スコア・判定 | **編集する** |
| `tools/try_concentration.py` | カメラなしで判定を試す | 場面を足してよい |
| `tools/rescore_csv.py` | 記録データに判定を当て直す | 使う |
| `jrep_monitor/features.py` | 顔ランドマーク → 生データの計算 | 新しい生データを作りたいとき |
| `jrep_monitor/app.py` | 画面・計測の流れ | 基本触らない |
| `jrep_monitor/blink.py` | 瞬きの検出 | 基本触らない |
| `jrep_monitor/vpg.py` | 脈波（心拍・推定血圧） | 基本触らない |
| `jrep_monitor/config.py` | カメラ番号・送信先・通知のタイミング | カメラ番号を変えるとき |
| `jrep_monitor/landmarks/`, `models/` | 顔・虹彩の検出モデル | 触らない |

新しい生データ（例: 口の開き＝あくび）を使いたいときは、
`features.py` で計算 → `concentration.py` の `FocusFeatures` に項目を追加 →
`app.py` の `FocusFeatures(...)` を作っている所（`# ---- 集中スコアリング` の下）で値を渡します。
ランドマークの番号は [MediaPipe Face Mesh](https://github.com/google-ai-edge/mediapipe/blob/master/docs/solutions/face_mesh.md) を参照してください。

## 7. うまく動かないとき

| 症状 | 対処 |
|---|---|
| `pip install` で mediapipe が見つからない | Python が 3.13 以上になっている。3.11 などで venv を作り直す |
| `cv2` に `CascadeClassifier` がない | `pip uninstall opencv-python opencv-contrib-python` の後に `pip install -r requirements.txt` |
| 別のカメラ（iPhone など）が映る | `python run_monitor.py --no-gas --camera 0` |
| カメラが見つかりません | macOS の「システム設定 → プライバシーとセキュリティ → カメラ」でターミナルを許可 |
| 生データが「-」のまま | 顔がカメラに正面から映っているか確認（暗い・遠いと検出できない） |
