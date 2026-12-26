#!/usr/bin/env python3
"""在 100 条 BP 界面测试用例上评测 PC 侧头像识别原型（OpenCV）。

输出每个分类（real / composite / derived）以及总体的：
  检测精确率 / 检测召回率 / Top1 端到端准确率
并列出失败用例明细（漏检、误检、识别成其他英雄），作为「逐步测试开发」的回归基线。

用法：python tools/run_testset.py [--manifest <bp_testset/manifest.json>]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from avatar_match import AvatarMatcher, analyze, imread_u8  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST = Path(r"C:\Users\guhoo\WorkBuddy\2026-12-25-09-34-16\bp_testset\manifest.json")


def eval_case(matcher: AvatarMatcher, root: Path, case: dict) -> dict:
    img = imread_u8(root / case["image"])
    labels = case["labels"]
    dets = analyze(img, matcher)
    used = set()
    tp = top1 = fp = 0
    misses, wrong, extras = [], [], []
    matched_dets = set()
    for li, lab in enumerate(labels):
        best = None
        for di, d in enumerate(dets):
            if di in matched_dets:
                continue
            dist = ((d["x"] - lab["x"]) ** 2 + (d["y"] - lab["y"]) ** 2) ** 0.5
            if dist <= max(14.0, lab["r"] * 0.8) and (best is None or dist < best[0]):
                best = (dist, di)
        if best is None:
            misses.append(lab["name"])
            continue
        matched_dets.add(best[1])
        tp += 1
        pred = dets[best[1]]["top"][0]["name"]
        if pred == lab["name"]:
            top1 += 1
        else:
            wrong.append({"gt": lab["name"], "pred": pred,
                          "score": round(dets[best[1]]["top"][0]["score"], 3)})
    for di, d in enumerate(dets):
        if di not in matched_dets:
            fp += 1
            extras.append({"pred": d["top"][0]["name"],
                           "x": round(d["x"], 1), "y": round(d["y"], 1),
                           "score": round(d["top"][0]["score"], 3)})
    n = len(labels)
    fn = n - tp
    return {
        "id": case["id"], "category": case["category"], "transform": case["transform"],
        "n": n, "tp": tp, "fp": fp, "fn": fn, "top1": top1,
        "misses": misses, "wrong": wrong, "extras": extras,
    }


def aggregate(rows: list[dict]) -> dict:
    tp = sum(r["tp"] for r in rows)
    fp = sum(r["fp"] for r in rows)
    fn = sum(r["fn"] for r in rows)
    top1 = sum(r["top1"] for r in rows)
    n = sum(r["n"] for r in rows)
    return {
        "cases": len(rows), "labels": n,
        "precision": round(tp / (tp + fp), 4) if tp + fp else 1.0,
        "recall": round(tp / n, 4) if n else 0.0,
        "top1_accuracy": round(top1 / n, 4) if n else 0.0,
        "top1_given_detected": round(top1 / tp, 4) if tp else 0.0,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    ap.add_argument("--only", default="", help="只评测某个分类（real/composite/derived）")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    manifest_path = Path(args.manifest)
    root = manifest_path.parent
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    cases = manifest["cases"]
    if args.only:
        cases = [c for c in cases if c["category"] == args.only]

    matcher = AvatarMatcher()
    t0 = time.time()
    rows = []
    for c in cases:
        r = eval_case(matcher, root, c)
        rows.append(r)
        if args.verbose:
            flag = "OK " if (not r["misses"] and not r["wrong"] and not r["extras"]) else "ERR"
            print(f"{flag} {r['id']} {r['category']:9s} {r['transform']:22s} "
                  f"{r['top1']}/{r['n']} miss={r['misses']} wrong={[(w['gt'], w['pred']) for w in r['wrong']]} "
                  f"extra={[e['pred'] for e in r['extras']]}")
    elapsed = time.time() - t0

    print(f"\n== 测试集评测完成：{len(rows)} 条用例，{sum(r['n'] for r in rows)} 个真值头像，耗时 {elapsed:.1f}s ==")
    for cat in ("real", "composite", "derived"):
        sub = [r for r in rows if r["category"] == cat]
        if sub:
            print(f"[{cat:9s}] {json.dumps(aggregate(sub), ensure_ascii=False)}")
    print(f"[{'ALL':9s}] {json.dumps(aggregate(rows), ensure_ascii=False)}")

    fails = [r for r in rows if r["misses"] or r["wrong"] or r["extras"]]
    print(f"\n不完全正确用例 {len(fails)}/{len(rows)}：")
    for r in fails:
        bits = []
        if r["misses"]:
            bits.append(f"漏检 {r['misses']}")
        if r["wrong"]:
            bits.append("错认 " + ", ".join(f"{w['gt']}→{w['pred']}({w['score']})" for w in r["wrong"]))
        if r["extras"]:
            bits.append("误检 " + ", ".join(e["pred"] for e in r["extras"]))
        print(f"  {r['id']} {r['category']:9s} {r['transform']:22s} | " + " ; ".join(bits))

    out = root / "eval_report.json"
    out.write_text(json.dumps({
        "summary": {cat: aggregate([r for r in rows if r["category"] == cat]) for cat in ("real", "composite", "derived")},
        "overall": aggregate(rows),
        "rows": rows,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\nreport ->", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
