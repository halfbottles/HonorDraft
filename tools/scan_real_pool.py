#!/usr/bin/env python3
"""对采集到的真实截图候选池做自动初筛：圆头像检测、环色统计、感知哈希去重。

输出 <out>/pool_scan.json：每张图一行特征 + 是否疑似 BP 界面 + dHash 家族代表。
"""
from __future__ import annotations

import concurrent.futures as cf
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from avatar_match import detect_circles, circle_crop, ring_color  # noqa: E402


def dhash54(gray: np.ndarray, size: int = 8) -> int:
    small = cv2.resize(gray, (size + 1, size), interpolation=cv2.INTER_AREA)
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    v = 0
    for b in bits:
        v = (v << 1) | int(b)
    return v


def ham(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def scan_one(args):
    idx, meta, root = args
    p = Path(root) / meta["file"]
    data = np.fromfile(str(p), dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        return {"idx": idx, "file": meta["file"], "ok": False}
    h, w = img.shape[:2]
    scale = 1.0
    if w > 640:
        scale = 640.0 / w
        img = cv2.resize(img, (640, int(round(h * scale))), interpolation=cv2.INTER_AREA)
    hh, ww = img.shape[:2]
    cs = detect_circles(img)
    rings = {"red": 0, "blue": 0, "none": 0}
    for c in cs:
        col, _ = ring_color(img, c["x"], c["y"], c["r"])
        rings[col] = rings.get(col, 0) + 1
    # 行聚类（按 y 分组），统计最大同行人数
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
    return {
        "idx": idx, "ok": True, "file": meta["file"], "title": meta.get("title", ""),
        "query": meta.get("query", ""), "link": meta.get("link", ""),
        "w": w, "h": h, "ratio": round(w / max(1, h), 3),
        "circles": len(cs), "rows": [len(r) for r in rows], "max_row": max_row,
        "rings": rings, "dhash": dhash54(gray),
        "circle_list": [[round(c["x"], 1), round(c["y"], 1), round(c["r"], 1), c["ring"], round(c["ring_strength"], 2)] for c in cs],
    }


def main():
    out_dir = Path(sys.argv[1])
    raw_dir = out_dir / "raw"
    metas = [json.loads(l) for l in (out_dir / "raw_meta.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    tasks = [(i, m, str(raw_dir)) for i, m in enumerate(metas)]
    rows = []
    with cf.ProcessPoolExecutor(max_workers=8) as ex:
        for i, r in enumerate(ex.map(scan_one, tasks, chunksize=8)):
            rows.append(r)
            if (i + 1) % 100 == 0:
                print(f"scanned {i+1}/{len(tasks)}", flush=True)
    ok = [r for r in rows if r.get("ok")]
    # 疑似 BP：至少 4 个圆，且有同行 >= 3
    for r in ok:
        r["likely_bp"] = bool(r["circles"] >= 4 and r["max_row"] >= 3)
        r["strong_bp"] = bool(r["circles"] >= 8 and r["max_row"] >= 4 and (r["rings"]["red"] + r["rings"]["blue"]) >= 3)
    (out_dir / "pool_scan.json").write_text(json.dumps({"rows": ok}, ensure_ascii=False), encoding="utf-8")
    print("ok", len(ok), "likely_bp", sum(1 for r in ok if r["likely_bp"]),
          "strong_bp", sum(1 for r in ok if r["strong_bp"]))


if __name__ == "__main__":
    main()
