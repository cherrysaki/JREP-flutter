# -*- coding: utf-8 -*-
"""VPG（顔の色変化から脈波・心拍・推定血圧を出す）解析"""

import numpy as np


def find_minima_times(t, g2):
    x, y = g2.tolist(), t.tolist()
    min_times, min_indices = [], []
    for i in range(len(x) - 2):
        if (x[i+1]-x[i] < 0) and (x[i+2]-x[i+1] >= 0) and (x[i+1] < 0):
            min_times.append(y[i+1]); min_indices.append(i+1)
    return min_times, min_indices

def second_derivative(y, t):
    return np.gradient(np.gradient(y, t, edge_order=2), t, edge_order=2)

def first_two_extrema_on_dd(seg_t, seg_y):
    seg_dd = second_derivative(seg_y, seg_t)
    max_idx, min_idx = [], []
    for i in range(len(seg_dd) - 2):
        if (seg_dd[i+1]-seg_dd[i] > 0) and (seg_dd[i+2]-seg_dd[i+1] <= 0): max_idx.append(i+1)
        if (seg_dd[i+1]-seg_dd[i] < 0) and (seg_dd[i+2]-seg_dd[i+1] >= 0): min_idx.append(i+1)
    def get(lst, n): return (seg_t[lst[n]], seg_dd[lst[n]]) if len(lst) > n else None
    return get(max_idx,0), get(min_idx,0), get(max_idx,1), get(min_idx,1), seg_dd

def compute_all_cycles_features(t, g2):
    _, min_idx = find_minima_times(t, g2)
    results = []
    for k in range(len(min_idx) - 1):
        i0, i1 = min_idx[k], min_idx[k+1]
        T = t[i1] - t[i0]
        if T <= 0: continue
        hr_seg = int(60.0 / T)
        if hr_seg < 40 or hr_seg > 200: continue
        seg_t, seg_y = t[i0:i1+1], g2[i0:i1+1]
        if len(seg_t) < 5: continue
        a, b, c, d, seg_dd = first_two_extrema_on_dd(seg_t, seg_y)
        def tv(x): return (x[0], x[1]) if x else (None, None)
        _, a_val = tv(a); _, b_val = tv(b); _, d_val = tv(d)
        ratio_b_a = ratio_d_a = 0.0
        if a_val and abs(a_val) > 1e-9:
            ratio_b_a = (b_val or 0.0) / a_val
            ratio_d_a = (d_val or 0.0) / a_val
        results.append({"hr": hr_seg, "a_val": a_val, "b_val": b_val, "d_val": d_val,
                        "ratio_b_a": ratio_b_a, "ratio_d_a": ratio_d_a})
    return results
