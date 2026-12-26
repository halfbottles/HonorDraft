#!/usr/bin/env python3
"""在 4 张真实 BP 截图上评测「圆检测 + 头像匹配」端到端识别率。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from avatar_match import AvatarMatcher, imread_u8, analyze, circle_crop

ROOT = Path(__file__).resolve().parent.parent
IMG_DIR = Path(r"C:\Users\guhoo\WorkBuddy\2026-12-25-09-34-16\searched-images")


def evaluate(matcher: AvatarMatcher, min_score=0.55, min_margin=0.08,
             min_luma_std=30.0, roi=(0.22, 0.10, 0.78, 0.90),
             param2_levels=(12, 16, 20, 24, 28), verbose=False) -> dict:
    gt_all = json.loads((ROOT / "tools" / "bp_eval_circles.json").read_text(encoding="utf-8"))
    cases = json.loads((ROOT / "tools" / "bp_eval_groundtruth.json").read_text(encoding="utf-8"))
    tp = fp = fn = top1 = top3 = 0
    per_case = []
    for case in cases["cases"]:
        fn_img = case["file"]
        img = imread_u8(IMG_DIR / fn_img)
        if case["kind"] != "ban_phase":
            per_case.append({"file": fn_img, "kind": case["kind"], "skipped": True})
            continue
        truth = gt_all[fn_img]
        matched_gt = set()
        hits = []
        for r in analyze(img, matcher, min_score=min_score, min_margin=min_margin,
                         min_luma_std=min_luma_std, roi=roi, param2_levels=param2_levels):
            best = None
            for i, t in enumerate(truth):
                if i in matched_gt:
                    continue
                d = ((r["x"] - t["x"]) ** 2 + (r["y"] - t["y"]) ** 2) ** 0.5
                if d <= 12 and (best is None or d < best[0]):
                    best = (d, i, t)
            if best is None:
                fp += 1
                if verbose:
                    print(f"  FP {fn_img[-12:]} ({r['x']},{r['y']}) -> {r['top'][0]['name']} {r['top'][0]['score']:.2f}")
                continue
            d, i, t = best
            matched_gt.add(i)
            tp += 1
            pred = r["top"][0]["name"]
            if pred == t["name"]:
                top1 += 1
            if any(x["name"] == t["name"] for x in r["top"]):
                top3 += 1
            hits.append((t["name"], pred, round(r["top"][0]["score"], 2), round(r["margin"], 2)))
        fn += len(truth) - len(matched_gt)
        if verbose:
            print(f"  {fn_img[-12:]}: TP {len(matched_gt)}/{len(truth)} "
                  f"| correct {sum(1 for a,b,_,_ in hits if a==b)}/{len(hits)}")
            for a, b, s, mg in hits:
                if a != b:
                    print(f"    MISS gt={a} pred={b} score={s} margin={mg}")
        per_case.append({"file": fn_img, "kind": "ban_phase", "gt": len(truth),
                         "detected": len(matched_gt), "correct": sum(1 for a, b, _, _ in hits if a == b)})
    return {
        "tp": tp, "fp": fp, "fn": fn, "top1": top1, "top3": top3,
        "recall": tp / (tp + fn) if tp + fn else 0,
        "precision": tp / (tp + fp) if tp + fp else 0,
        "top1_acc": top1 / (tp + fn) if tp + fn else 0,
        "end_to_end_acc": top1 / (tp + fn) if tp + fn else 0,
        "per_case": per_case,
    }


if __name__ == "__main__":
    m = AvatarMatcher()
    print("=== 默认参数 ===")
    res = evaluate(m, verbose=True)
    print(json.dumps({k: v for k, v in res.items() if k != "per_case"}, ensure_ascii=False, indent=2))
    print("\n=== 鲁棒性扫描（纹理过滤固定，调 score/margin） ===")
    for ms in (0.45, 0.50, 0.55, 0.60):
        for mm in (0.04, 0.08, 0.12):
            r = evaluate(m, min_score=ms, min_margin=mm)
            print(f"score>={ms:.2f} margin>={mm:.2f}: TP={r['tp']:2d} FP={r['fp']:2d} FN={r['fn']:2d} "
                  f"| recall={r['recall']:.1%} precision={r['precision']:.1%} Top1={r['top1']}/25")
