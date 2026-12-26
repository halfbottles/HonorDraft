#!/usr/bin/env python3
"""实验：圆候选局部精修（小范围平移/半径 + 多尺度裁切重打分）对 100 条回归集的影响。"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parent))
from avatar_match import (AvatarMatcher, DISC_BOOL, circle_crop, detect_circles, imread_u8)  # noqa: E402

ROOT = Path(r"C:\Users\guhoo\WorkBuddy\2026-12-25-09-34-16\bp_testset")


def analyze_refine(img, matcher, min_score=0.50, min_margin=0.045, min_luma_std=20.0,
                   crop_ratio=0.80, offsets=(-2.0, 0.0, 2.0), drs=(-1.0, 0.0, 1.0),
                   ratios=None, refine_below=1.0, pick="score", **kw):
    if ratios is None:
        ratios = (crop_ratio,)
    out = []
    for c in detect_circles(img, **kw):
        best = None
        for cr in ratios:
            for dy in offsets:
                for dx in offsets:
                    for dr in drs:
                        px, py, pr = c["x"] + dx, c["y"] + dy, c["r"] + dr
                        crop = circle_crop(img, px, py, pr, ratio=cr)
                        lab = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB)
                        ls = float(lab[:, :, 0][DISC_BOOL].std())
                        if ls < min_luma_std:
                            continue
                        top, margin = matcher.match(crop, topk=3)
                        s = top[0]["score"]
                        if pick == "score":
                            key = s
                        elif pick == "mix":
                            key = s + 0.5 * margin
                        else:
                            key = margin
                        if best is None or key > best[0]:
                            best = (key, {"x": round(px, 1), "y": round(py, 1), "r": round(pr, 1),
                                          "ring": c["ring"], "ring_strength": c["ring_strength"],
                                          "votes": c["votes"], "top": top, "margin": margin, "luma_std": round(ls, 1)})
            if best is not None and best[1]["top"][0]["score"] >= refine_below and refine_below < 1.0:
                break
        if best is None:
            continue
        r = best[1]
        if r["top"][0]["score"] < min_score or r["margin"] < min_margin:
            continue
        out.append(r)
    return out


def evaluate(man, mt, **kw):
    agg = {}
    for c in man["cases"]:
        img = imread_u8(ROOT / c["image"])
        labels = c["labels"]
        dets = analyze_refine(img, mt, **kw)
        used = set()
        tp = top1 = 0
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
            used.add(best[1]); tp += 1
            if dets[best[1]]["top"][0]["name"] == lab["name"]:
                top1 += 1
        fp = len(dets) - len(used)
        a = agg.setdefault(c["category"], [0, 0, 0, 0])
        a[0] += len(labels); a[1] += tp; a[2] += fp; a[3] += top1
    return agg


def fmt(agg):
    tp = sum(a[1] for a in agg.values()); fp = sum(a[2] for a in agg.values())
    n = sum(a[0] for a in agg.values()); t1 = sum(a[3] for a in agg.values())
    return (f"ALL P{tp/(tp+fp):.4f} R{tp/n:.4f} T{t1/n:.4f} | " +
            " | ".join(f"{k}:P{a[1]/(a[1]+a[2]):.3f} R{a[1]/a[0]:.3f} T{a[3]/a[0]:.3f}" for k, a in agg.items()))


if __name__ == "__main__":
    man = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    mt = AvatarMatcher()
    cfgs = [
        dict(offsets=(0.0,), drs=(0.0,), ratios=(0.80,)),
        dict(pick="score"),
        dict(pick="mix"),
        dict(pick="score", ratios=(0.80, 0.88)),
        dict(pick="mix", ratios=(0.76, 0.82, 0.88)),
        dict(pick="score", offsets=(-3.0, -1.5, 0.0, 1.5, 3.0), drs=(-2.0, 0.0, 2.0)),
    ]
    for kw in cfgs:
        s = time.time()
        print(kw, "->", fmt(evaluate(man, mt, **kw)), f"[{time.time()-s:.1f}s]", flush=True)
