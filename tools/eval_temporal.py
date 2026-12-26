#!/usr/bin/env python3
"""真实截图 × 模拟摄像头退化序列 上的「连续视频增强」评测。

对 3 张已标注真值的真实 BP 截图，各生成 N 帧带相机退化的画面
（轻微透视/旋转/缩放抖动、亮度伽马、运动模糊、噪点、JPEG 压缩、屏幕高光遮挡等），
逐帧跑 PC 侧 OpenCV 识别原型，再把每帧结果送入 DraftTracker（与 Swift 端同算法），比较：
  - 单帧原始识别的平均精确率 / 召回率 / Top1 准确率
  - 连续视频增强后的最终精确率 / 召回率 / Top1 准确率
  - 第几帧累计到完整真值

用法：python tools/eval_temporal.py [--frames 14]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from avatar_match import AvatarMatcher, analyze, imread_u8  # noqa: E402
from camera_sim import camera_transform, photometric  # noqa: E402
from draft_tracker import DraftTracker, Observation, ScanResult, names  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
IMG_DIR = Path(r"C:\Users\guhoo\WorkBuddy\2026-12-25-09-34-16\searched-images")


def map_truth(truth: list[dict], H: np.ndarray, w: int, h: int) -> list[dict]:
    pts = np.float32([[t["x"], t["y"]] for t in truth]).reshape(-1, 1, 2)
    warped = cv2.perspectiveTransform(pts, H).reshape(-1, 2)
    out = []
    for t, (x, y) in zip(truth, warped):
        out.append({"x": float(x), "y": float(y), "r": t["r"], "name": t["name"]})
    return out


def frame_to_result(dets: list[dict], truth: list[dict], w: int, h: int) -> tuple[ScanResult, dict]:
    """把一帧检测结果对应到真值，返回该帧的原始识别任务结果与统计。"""
    used = set()
    obs, tp, fp, top1, detail = [], 0, 0, 0, []
    for d in dets:
        best = None
        for i, t in enumerate(truth):
            if i in used:
                continue
            dist = ((d["x"] - t["x"]) ** 2 + (d["y"] - t["y"]) ** 2) ** 0.5
            if dist <= max(14, t["r"] * 0.75) and (best is None or dist < best[0]):
                best = (dist, i, t)
        pred = d["top"][0]["name"]
        conf = float(d["top"][0]["score"])
        # 送入连续增强的始终是「预测结果」而非真值：误检/误配也会参与投票，
        # 只有跨帧反复出现同一预测才会被确认。
        obs.append(Observation("p:" + pred, pred, conf, d["x"] / w, d["y"] / h))
        if best is None:
            fp += 1
            detail.append(("FP", pred, None))
            continue
        used.add(best[1])
        tp += 1
        ok = pred == best[2]["name"]
        top1 += int(ok)
        detail.append(("TP" if ok else "MISS", pred, best[2]["name"]))
    fn = len(truth) - len(used)
    res = ScanResult(banned=obs)
    return res, {"tp": tp, "fp": fp, "fn": fn, "top1": top1, "detail": detail}


def evaluate_case(matcher: AvatarMatcher, file: str, truth: list[dict], frames: int,
                  rng: np.random.Generator, verbose: bool = True) -> dict:
    img = imread_u8(IMG_DIR / file)
    h, w = img.shape[:2]
    tracker = DraftTracker()
    raw_tp = raw_fp = raw_fn = raw_top1 = 0
    raw_ps, raw_rs, raw_t1s = [], [], []
    confirm_frame = None
    gt_names = {t["name"] for t in truth}
    raw_obs_total = len(truth)

    for fi in range(frames):
        defect = fi in (3, 9)  # 第 4、10 帧模拟失焦/高光缺陷
        warped, H = camera_transform(img, rng)
        frame_img = photometric(warped, rng, defect)
        fh, fw = frame_img.shape[:2]
        t_truth = map_truth(truth, H, w, h)
        # 位移后的真值点缩放到降采样后的画面尺寸
        sx, sy = fw / w, fh / h
        for t in t_truth:
            t["x"] *= sx
            t["y"] *= sy
        dets = analyze(frame_img, matcher)
        raw_res, st = frame_to_result(dets, t_truth, fw, fh)
        raw_tp += st["tp"]
        raw_fp += st["fp"]
        raw_fn += st["fn"]
        raw_top1 += st["top1"]
        # 帧内指标
        p = st["tp"] / (st["tp"] + st["fp"]) if st["tp"] + st["fp"] else 1.0
        r = st["tp"] / (st["tp"] + st["fn"]) if st["tp"] + st["fn"] else 1.0
        raw_ps.append(p); raw_rs.append(r); raw_t1s.append(st["top1"] / len(truth))
        stable = tracker.ingest(raw_res)
        got = names(stable, "banned")
        if confirm_frame is None and got >= gt_names:
            confirm_frame = fi + 1
        if verbose:
            print(f"    帧 {fi + 1:2d} {'[缺陷]' if defect else '      '} 原始 {st['tp']:2d}对/{st['fp']}误/{st['fn']}漏 "
                  f"| 累计确认 {len(got):2d}/{len(gt_names)}")
    final = tracker.snapshot
    got = names(final, "banned")
    tp = len(got & gt_names)
    metrics = {
        "file": file[-16:],
        "gt": len(gt_names),
        "raw_precision_avg": float(np.mean(raw_ps)),
        "raw_recall_avg": float(np.mean(raw_rs)),
        "raw_top1_avg": float(np.mean(raw_t1s)),
        "raw_last_precision": raw_ps[-1],
        "raw_last_recall": raw_rs[-1],
        "tracker_final_precision": tp / len(got) if got else 0.0,
        "tracker_final_recall": tp / len(gt_names),
        "tracker_final_top1": tp / len(gt_names),  # 已确认项即最终输出，名对才算对
        "confirm_frame": confirm_frame,
        "final_names": sorted(got),
        "gt_names": sorted(gt_names),
    }
    return metrics


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", type=int, default=14)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    matcher = AvatarMatcher()
    circles = json.loads((ROOT / "tools" / "bp_eval_circles.json").read_text(encoding="utf-8"))
    cases = json.loads((ROOT / "tools" / "bp_eval_groundtruth.json").read_text(encoding="utf-8"))["cases"]
    rng = np.random.default_rng(args.seed)

    reports = []
    for case in cases:
        if case["kind"] != "ban_phase":
            continue
        truth = circles[case["file"]]
        print(f"=== {case['file'][-22:]}  ({len(truth)} 个圆头像真值, {args.frames} 帧退化序列) ===")
        rep = evaluate_case(matcher, case["file"], truth, args.frames, rng)
        reports.append(rep)
        print(f"  → 单帧原始均值: P={rep['raw_precision_avg']:.3f} R={rep['raw_recall_avg']:.3f} "
              f"Top1={rep['raw_top1_avg']:.3f} | 末帧原始: P={rep['raw_last_precision']:.3f} R={rep['raw_last_recall']:.3f}")
        print(f"  → 连续增强最终: P={rep['tracker_final_precision']:.3f} R={rep['tracker_final_recall']:.3f} "
              f"| 第 {rep['confirm_frame']} 帧凑齐真值")
        if rep["final_names"] != rep["gt_names"]:
            print("    差异:", "多出", sorted(set(rep["final_names"]) - set(rep["gt_names"])),
                  "缺少", sorted(set(rep["gt_names"]) - set(rep["final_names"])))

    if reports:
        print("\n=== 汇总（3 张有效截图，去重唯一英雄 {:.0f} 位）===".format(
            sum(r["gt"] for r in reports) / 1 if False else sum(r["gt"] for r in reports)))
        print("单帧原始平均: P={:.3f} R={:.3f} Top1={:.3f}".format(
            float(np.mean([r["raw_precision_avg"] for r in reports])),
            float(np.mean([r["raw_recall_avg"] for r in reports])),
            float(np.mean([r["raw_top1_avg"] for r in reports]))))
        print("连续增强最终: P={:.3f} R={:.3f}".format(
            float(np.mean([r["tracker_final_precision"] for r in reports])),
            float(np.mean([r["tracker_final_recall"] for r in reports]))))
    out = ROOT / "tools" / "temporal_eval_report.json"
    out.write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding="utf-8")
    print("report ->", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
