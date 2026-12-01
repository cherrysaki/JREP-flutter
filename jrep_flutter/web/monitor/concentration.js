// 集中スコアの計算（python/jrep_monitor/concentration.py の JavaScript 版）
//
// Web アプリ（https://jrep-app.vercel.app）の集中判定はこのファイルで決まる。
// 数字や計算を変えるときは、Python 版と同じ変更をここにも入れると両者の判定が揃う。
// 各値の意味は python/jrep_monitor/concentration.py のコメントを参照。

// 集中とみなすスコア（これ以上なら「集中している」）
export const FOCUS_THRESHOLD = 60;

// 頭の向き（度）: [LIMIT, WEIGHT]
const HEAD_YAW = [30.0, 16];
const HEAD_PITCH = [22.0, 10];
const HEAD_ROLL = [25.0, 4];
// 頭の揺れ（度の標準偏差）
const HEAD_YAW_STD = [8.0, 18];
const HEAD_PITCH_STD = [6.0, 8];
// 視線の位置: [CENTER, ALLOW, RANGE, WEIGHT]
const GAZE_X = [0.5, 0.18, 0.18, 10];
const GAZE_Y = [0.45, 0.28, 0.25, 8];
// 視線の揺れ
const GAZE_X_STD = [0.12, 6];
const GAZE_Y_STD = [0.18, 4];
// 眠気
const DROWSY = [0.35, 22];
// 目の開き: [しきい値, 減点]
const EAR_VERY_LOW = [0.17, 14];
const EAR_LOW = [0.2, 7];
// 瞬き（回/分）
const BLINK_TOO_FEW = [4, 5];
const BLINK_TOO_MANY = [32, 7];

// |value| が 0 → 0、limit 以上 → 1
function ramp(value, limit) {
  if (limit <= 0) return 1.0;
  return Math.min(Math.abs(value) / limit, 1.0);
}

// |value| が allow までは 0、そこから width 超えると 1
function over(value, allow, width) {
  const excess = Math.abs(value) - allow;
  if (excess <= 0) return 0.0;
  return width > 0 ? Math.min(excess / width, 1.0) : 1.0;
}

// f: { yaw, pitch, roll, yawStd, pitchStd, gazeX, gazeY, gazeXStd, gazeYStd,
//      ear, blinkRatePerMin, drowsyRatio, faceX, faceY, faceAreaRatio, seatedPercentage, elapsedSec }
// 戻り値: { score: 0〜100, penalties: { 項目名: 減点 } }
export function computeConcentrationScore(f) {
  const p = {};
  p['頭の向き'] =
    ramp(f.yaw, HEAD_YAW[0]) * HEAD_YAW[1] +
    ramp(f.pitch, HEAD_PITCH[0]) * HEAD_PITCH[1] +
    ramp(f.roll, HEAD_ROLL[0]) * HEAD_ROLL[1];
  p['頭の揺れ'] =
    ramp(f.yawStd, HEAD_YAW_STD[0]) * HEAD_YAW_STD[1] +
    ramp(f.pitchStd, HEAD_PITCH_STD[0]) * HEAD_PITCH_STD[1];
  p['視線の位置'] =
    over(f.gazeX - GAZE_X[0], GAZE_X[1], GAZE_X[2]) * GAZE_X[3] +
    over(f.gazeY - GAZE_Y[0], GAZE_Y[1], GAZE_Y[2]) * GAZE_Y[3];
  p['視線の揺れ'] =
    ramp(f.gazeXStd, GAZE_X_STD[0]) * GAZE_X_STD[1] + ramp(f.gazeYStd, GAZE_Y_STD[0]) * GAZE_Y_STD[1];
  p['眠気'] = ramp(f.drowsyRatio, DROWSY[0]) * DROWSY[1];
  p['目の開き'] = f.ear < EAR_VERY_LOW[0] ? EAR_VERY_LOW[1] : f.ear < EAR_LOW[0] ? EAR_LOW[1] : 0;
  p['瞬き'] =
    f.blinkRatePerMin < BLINK_TOO_FEW[0]
      ? BLINK_TOO_FEW[1]
      : f.blinkRatePerMin > BLINK_TOO_MANY[0]
        ? BLINK_TOO_MANY[1]
        : 0;
  const total = Object.values(p).reduce((s, v) => s + v, 0);
  const score = Math.max(0, Math.min(100, Math.round(100 - total)));
  return { score, penalties: p };
}

export function judgeFocused(score, f) {
  if (score === null || score === undefined) return false;
  return score >= FOCUS_THRESHOLD;
}
