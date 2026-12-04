# 顔・目の生データ保存（all3.py）

統合モニター all3.py です。「開始」から「停止」まで、顔全体の全ランドマーク（478点）、
左右の目・虹彩のモデル出力、瞬きなどの計算結果をフレームごとに
`focus_data/face_raw/` へ JSONL で保存します。カメラ画像・動画は保存しません。

`data/` を相対パスで読むため、このフォルダで起動してください。

```bash
cd python/face_raw
python all3.py
```

テスト:

```bash
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -p test_face_recording.py -v
```

保存項目・座標系・読込例は [README_FACE_RAW.txt](README_FACE_RAW.txt) を参照してください。
