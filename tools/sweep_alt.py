#!/usr/bin/env python3
"""对比圆检测方案（ALT 霍夫 vs 旧梯度多档）在 100 条测试集上的召回/精确率。"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from avatar_match import AvatarMatcher, analyze, circle_crop, imread_u8, ring_color, DISC_BOOL  # noqa: E402

ROOT = Path(r"C:\Users\guhoo\WorkBuddy\2026-12-25-09-34-16\bp_testset")


def detect_alt(img, dp=1.5, p1=200, p2=0.7, min_dist_frac=0.036, min_r=0.045, max_r=0.105):
    h, w = img.shape[:2]
    gray = cv2.medianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), 5)
    cs = cv2.HoughCircles(gray, cv2.HOUGH_GRADIENT_ALT, dp=dp,
                          minDist=max(24, int(w * min_dist_frac)), param1=p1, param2=p2,
                          minRadius=int(min(w, h) * min_r), maxRadius=int(min(w, h) * max_r))
    clusters: list[list[tuple[float, float, float]]] = []
    pts = [] if cs is None else [(float(a), float(b), float(c)) for a, b, c in cs[0]]
    for x, y, r in pts:
        if not (0 <= x < w and 0 <= y < h):
            continue
        placed = False
        for cl in clusters:
            cx = sum(p[0] for p in cl) / len(cl)
            cy = sum(p[1] for p in cl) / len(cl)
            cr = sum(p[2] for p in cl) / len(cl)
            if (x - cx) ** 2 + (y - cy) ** 2 <= max(10.0, 0.45 * max(r, cr)) ** 2:
                cl.append((x, y, r))
                placed = True
                break
        if not placed:
            clusters.append([(x, y, r)])
    out = []
    for cl in clusters:
        rs = sorted(p[2] for p in cl)
        med = rs[len(rs) // 2]
        x, y, r = min(cl, key=lambda p: abs(p[2] - med))
        color, strength = ring_color(img, x, y, r)
        out.append({"x": round(x, 1), "y": round(y, 1), "r": round(r, 1),
                    "ring": color, "ring_strength": strength, "votes": 1})
    out.sort(key=lambda c: (round(c["y"] / (0.06 * h)), c["x"]))
    return out


def analyze_with(det, img, matcher, min_score, min_margin, min_luma_std=30.0, crop_ratio=0.88):
    res = []
    for c in det:
        crop = circle_crop(img, c["x"], c["y"], c["r"], ratio=crop_ratio)
        lab = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB)
        luma_std = float(lab[:, :, 0][DISC_BOOL].std())
        if luma_std < min_luma_std:
            continue
        top, margin = matcher.match(crop, topk=3)
        if top[0]["score"] < min_score or margin < min_margin:
            continue
        res.append({**c, "top": top, "margin": margin, "luma_std": round(luma_std, 1)})
    return res


def eval_det(man, matcher, det_fn, min_score=0.55, min_margin=0.08):
    agg = {}
    for c in man["cases"]:
        img = imread_u8(ROOT / c["image"])
        labels = c["labels"]
        dets = analyze_with(det_fn(img), img, matcher, min_score, min_margin)
        used = set()
        tp = top1 = fp = 0
        for lab in labels:
            best = None
            for di, d in enumerate(dets):
                if di in used:
                    continue
                dist = ((d["x"] - lab["x"]) ** 2 + (d["y"] - lab["y"]) ** 2) ** 0.5
                if dist <= max(14.0, lab["r"] * 0.8) and (best is None or dist < best[0]):
                    best = (dist, di)
            if best is None:
                continue
            used.add(best[1])
            tp += 1
            if dets[best[1]]["top"][0]["name"] == lab["name"]:
                top1 += 1
        fp = len(dets) - len(used)
        a = agg.setdefault(c["category"], [0, 0, 0, 0, 0])
        a[0] += len(labels); a[1] += tp; a[2] += fp; a[3] += top1; a[4] += 1
    out = {}
    for k, (n, tp, fp, top1, cases) in agg.items():
        out[k] = dict(n=n, P=round(tp / max(tp + fp, 1), 4), R=round(tp / n, 4), top1=round(top1 / n, 4))
    return out


if __name__ == "__main__":
    man = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    small = [c for c in man["cases"] if c["category"] == "derived"]
    if "--derived" in sys.argv:
        man = {"cases": small}
    mt = AvatarMatcher()
    t0 = time.time()
    for dp, p1, p2 in [(1.5, 200, 0.7), (1.5, 150, 0.6), (1.5, 300, 0.9), (1.2, 200, 0.8)]:
        s = time.time()
        r = eval_det(man, mt, lambda im, dp=dp, p1=p1, p2=p2: detect_alt(im, dp, p1, p2))
        print(f"ALT dp={dp} p1={p1} p2={p2}: {json.dumps(r)} [{time.time()-s:.1f}s]")
