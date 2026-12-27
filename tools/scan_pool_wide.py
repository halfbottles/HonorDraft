#!/usr/bin/env python3
"""真实截图候选池宽半径扫描：放小最小半径，兼容整屏截图里较小的禁用头像圆。

用法：python tools/scan_pool_wide.py --out DIR [--min-r 0.028] [--max-r 0.115]
输出 DIR/pool_scan_wide.json
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from avatar_match import detect_circles, ring_color  # noqa: E402


def dhash54(gray: np.ndarray, size: int = 8) -> int:
    small = cv2.resize(gray, (size + 1, size), interpolation=cv2.INTER_AREA)
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    v = 0
    for b in bits:
        v = (v << 1) | int(b)
    return v


def scan_one(args):
    idx, meta, root, min_r, max_r = args
    p = Path(root) / meta["file"]
    data = np.fromfile(str(p), dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        return {"idx": idx, "file": meta["file"], "ok": False}
    h, w = img.shape[:2]
    scale = 1.0
    if w > 720:
        scale = 720.0 / w
        img = cv2.resize(img, (720, int(round(h * scale))), interpolation=cv2.INTER_AREA)
    hh, ww = img.shape[:2]
    cs = detect_circles(img, min_r_frac=min_r, max_r_frac=max_r)
    rings = {"red": 0, "blue": 0, "none": 0}
    for c in cs:
        col, _ = ring_color(img, c["x"], c["y"], c["r"])
        rings[col] = rings.get(col, 0) + 1
    rows: list[list[dict]] = []
    for c in sorted(cs, key=lambda d: d["y"]):
        placed = False
        for row in rows:
            if abs(c["y"] - np.mean([d["y"] for d in row])) <= max(8.0, 0.35 * c["r"]):
                row.append(c)
                placed = True
                break
        if not placed:
            rows.append([c])
    max_row = max((len(r) for r in rows), default=0)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    # 环色与位置的加权：确认“红蓝环”集中在中央
    center = 0
    for c in cs:
        nx, ny = c["x"] / ww, c["y"] / hh
        if 0.12 <= nx <= 0.88 and 0.04 <= ny <= 0.92:
            center += 1
    return {
        "idx": idx, "ok": True, "file": meta["file"], "title": meta.get("title", ""),
        "query": meta.get("query", ""), "link": meta.get("page") or meta.get("link", ""),
        "w": w, "h": h, "ratio": round(w / max(1, h), 3),
        "circles": len(cs), "rows": [len(r) for r in rows], "max_row": max_row,
        "rings": rings, "center": center, "dhash": dhash54(gray),
        "circle_list": [[round(c["x"], 1), round(c["y"], 1), round(c["r"], 1), c["ring"], round(c["ring_strength"], 2)] for c in cs],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--min-r", type=float, default=0.028)
    ap.add_argument("--max-r", type=float, default=0.115)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()
    out = Path(args.out)
    raw_dir = out / "raw"
    metas = [json.loads(l) for l in (out / "raw_meta.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    tasks = [(i, m, str(raw_dir), args.min_r, args.max_r) for i, m in enumerate(metas)]
    rows = []
    with cf.ProcessPoolExecutor(max_workers=args.workers) as ex:
        for i, r in enumerate(ex.map(scan_one, tasks, chunksize=8)):
            rows.append(r)
            if (i + 1) % 200 == 0:
                print(f"scanned {i+1}/{len(tasks)}", flush=True)
    ok = [r for r in rows if r.get("ok")]
    # BP 条件（宽版）：圆够多、红蓝环出现、且大多在中央
    for r in ok:
        r["likely_bp"] = bool(r["circles"] >= 4 and r["max_row"] >= 3 and r["center"] >= max(3, r["circles"] * 0.6))
        r["strong_bp"] = bool(r["circles"] >= 6 and r["max_row"] >= 4
                              and (r["rings"]["red"] + r["rings"]["blue"]) >= 4
                              and r["center"] >= r["circles"] * 0.7)
    (out / "pool_scan_wide.json").write_text(json.dumps({"rows": ok}, ensure_ascii=False), encoding="utf-8")
    print("ok", len(ok), "likely_bp", sum(1 for r in ok if r["likely_bp"]),
          "strong_bp", sum(1 for r in ok if r["strong_bp"]))


if __name__ == "__main__":
    main()
