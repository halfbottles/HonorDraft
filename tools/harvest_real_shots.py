#!/usr/bin/env python3
"""采集「王者荣耀」真实 BP 界面截图候选（来源：360 图片搜索）。

只用于构建本地离线真实测试集，图片不进入仓库、不随 App 分发。
输出：
  <out>/raw/*.<ext>      下载到的候选图片
  <out>/raw_meta.jsonl   每张图的来源、标题、原图地址、页面地址、尺寸

用法：
  python tools/harvest_real_shots.py --out D:/tmp/bp_real100_raw --pages 3
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import json
import os
import re
import sys
import urllib.parse
from pathlib import Path

import cv2
import numpy as np
import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

DEFAULT_QUERIES = [
    "王者荣耀 禁用英雄 界面 截图",
    "王者荣耀 排位 禁英雄 界面 截图",
    "王者荣耀 10ban 界面 截图",
    "王者荣耀 10个ban位 截图",
    "王者荣耀 征召模式 禁用 界面",
    "王者荣耀 巅峰赛 禁用英雄 截图",
    "王者荣耀 bp 界面 截图",
    "王者荣耀 禁英雄 阶段 截图",
    "王者荣耀 S37 禁用英雄 界面",
    "王者荣耀 S38 禁用英雄 界面",
    "王者荣耀 S39 禁用英雄 界面",
    "王者荣耀 S40 禁用英雄 界面",
    "王者荣耀 排位 ban 界面",
    "王者荣耀 选英雄 禁用 截图",
    "王者荣耀 帮助禁用 界面",
    "王者荣耀 预选英雄 禁用 截图",
    "王者荣耀 KPL BP 界面",
    "王者荣耀 禁用英雄 选人 截图 手机",
    "王者荣耀 排位赛 禁用英雄 截图",
    "王者荣耀 禁什么英雄 截图",
    "王者荣耀 队友禁用 截图",
    "王者荣耀 禁用阶段 截图 最新",
    "王者荣耀 王者段位 禁用 截图",
    "王者荣耀 新赛季 禁用英雄 界面",
]


def search_360(query: str, pages: int, timeout: int = 25) -> list[dict]:
    out: list[dict] = []
    headers = {"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9",
               "Referer": "https://image.so.com/"}
    sn = 0
    step = 60
    for _ in range(pages):
        try:
            r = requests.get("https://image.so.com/j?",
                             params={"q": query, "sn": sn, "pn": step},
                             headers=headers, timeout=timeout)
            data = r.json()
        except Exception as e:  # noqa: BLE001
            print(f"  [search fail] {query} sn={sn}: {type(e).__name__} {e}", flush=True)
            break
        items = data.get("list") or []
        if not items:
            break
        for it in items:
            if not isinstance(it, dict):
                continue
            img = it.get("img") or ""
            if img.startswith("//"):
                img = "https:" + img
            if not img.startswith("http"):
                continue
            out.append({
                "query": query,
                "title": re.sub(r"<[^>]+>", "", str(it.get("title") or "")),
                "img": img,
                "thumb": it.get("thumb") or "",
                "imgkey": it.get("imgkey") or "",
                "link": it.get("link") or "",
                "width": int(it.get("width") or 0),
                "height": int(it.get("height") or 0),
            })
        if data.get("end"):
            break
        sn += len(items)
    return out


def download_one(item: dict, raw_dir: Path, timeout: int = 18) -> dict | None:
    key = item.get("imgkey") or hashlib.md5(item["img"].encode()).hexdigest()
    stem = re.sub(r"[^0-9a-zA-Z_.-]", "_", key.rsplit(".", 1)[0])[:48]
    ext_guess = ".png" if str(key).lower().endswith(".png") else ".jpg"
    dst = raw_dir / f"{stem}{ext_guess}"
    headers = {"User-Agent": UA, "Referer": "https://image.so.com/",
               "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8"}
    for attempt, url in enumerate([item["img"], item["thumb"]]):
        if not url:
            continue
        try:
            r = requests.get(url, headers=headers, timeout=timeout)
            if r.status_code != 200 or len(r.content) < 8_000:
                continue
            arr = np.frombuffer(r.content, dtype=np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if img is None:
                continue
            h, w = img.shape[:2]
            if w < 480 or h < 240 or w * h < 180_000:
                continue
            # 重新编码为 jpg/png 保证本地可读（部分源是 webp）
            forced = ".png" if r.content[:8] == b"\x89PNG\r\n\x1a\n" else ".jpg"
            real_dst = dst.with_suffix(forced)
            if not real_dst.exists():
                if forced == ".png":
                    real_dst.write_bytes(r.content)
                else:
                    cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 92])[1].tofile(str(real_dst))
            meta = dict(item)
            meta.update({"file": real_dst.name, "w": w, "h": h,
                         "used": "orig" if attempt == 0 else "thumb",
                         "bytes": real_dst.stat().st_size})
            return meta
        except Exception:  # noqa: BLE001
            continue
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--pages", type=int, default=2)
    ap.add_argument("--queries", default="")
    ap.add_argument("--workers", type=int, default=10)
    args = ap.parse_args()

    out = Path(args.out)
    raw = out / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    queries = ([q.strip() for q in args.queries.split("|") if q.strip()]
               if args.queries else DEFAULT_QUERIES)

    meta_path = out / "raw_meta.jsonl"
    seen_files = set()
    if meta_path.exists():
        for line in meta_path.read_text(encoding="utf-8").splitlines():
            try:
                seen_files.add(json.loads(line)["file"])
            except Exception:  # noqa: BLE001
                pass
    print(f"已有候选 {len(seen_files)} 张，开始采集 {len(queries)} 个查询 × {args.pages} 页", flush=True)

    all_items: list[dict] = []
    seen_keys = set()
    for q in queries:
        items = search_360(q, args.pages)
        new = 0
        for it in items:
            k = it["imgkey"] or it["img"]
            if k in seen_keys:
                continue
            seen_keys.add(k)
            all_items.append(it)
            new += 1
        print(f"  [{q}] 返回 {len(items)}，新增 {new}", flush=True)

    added = 0
    with cf.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(download_one, it, raw): it for it in all_items}
        for fut in cf.as_completed(futs):
            meta = fut.result()
            if not meta or meta["file"] in seen_files:
                continue
            seen_files.add(meta["file"])
            with meta_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(meta, ensure_ascii=False) + "\n")
            added += 1
            if added % 25 == 0:
                print(f"  已下载 {added} 张…", flush=True)
    print(f"完成：本次新增可用候选 {added} 张，累计 {len(seen_files)} 张 -> {raw}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
