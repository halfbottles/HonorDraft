#!/usr/bin/env python3
"""用百度图片搜索采集「王者荣耀」真实 BP 界面截图候选。

只用于本地离线真实测试集，不进入仓库、不随 App 分发。
输出 <out>/raw/* 与 <out>/raw_meta.jsonl。

用法：
  python tools/harvest_baidu_shots.py --out D:/tmp/bp_real_baidu --pages 4
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import json
import random
import re
import sys
import time
import urllib.parse
from pathlib import Path

import cv2
import numpy as np
import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

QUERIES = [
    "王者荣耀 禁用英雄 界面 截图",
    "王者荣耀 禁用英雄 界面 排位",
    "王者荣耀 10ban 禁用英雄 界面",
    "王者荣耀 10个ban位 截图",
    "王者荣耀 排位 禁英雄 截图",
    "王者荣耀 征召模式 禁用英雄 截图",
    "王者荣耀 巅峰赛 禁用英雄 截图",
    "王者荣耀 BP 界面 截图",
    "王者荣耀 禁用英雄 阶段 截图",
    "王者荣耀 新赛季 禁用英雄 界面",
    "王者荣耀 排位 禁英雄 界面 手机",
    "王者荣耀 选英雄 禁用 截图",
    "王者荣耀 禁英雄 界面",
    "王者荣耀 禁英雄 截图",
    "王者荣耀 10ban 截图",
    "王者荣耀 ban位 截图",
    "王者荣耀 排位赛 禁英雄 界面",
    "王者荣耀 征召 禁用 界面",
    "王者荣耀 禁用英雄 头像 界面",
    "王者荣耀 禁大乔 截图",
    "王者荣耀 禁瑶 截图",
    "王者荣耀 禁朵莉亚 截图",
    "王者荣耀 禁少司缘 截图",
    "王者荣耀 禁明世隐 截图",
    "王者荣耀 禁蔡文姬 截图",
    "王者荣耀 禁庄周 截图",
    "王者荣耀 禁孙膑 截图",
    "王者荣耀 禁墨子 截图",
    "王者荣耀 禁用英雄 怎么禁 截图",
    "王者荣耀 帮禁 截图",
    "王者荣耀 预选 禁用 截图",
    "王者荣耀 禁用完成 选英雄 截图",
    "王者荣耀 KPL BP 截图",
    "王者荣耀 比赛 禁用英雄 界面",
    "王者荣耀 体验服 禁用英雄 截图",
    "王者荣耀 钻石 禁用英雄 界面",
    "王者荣耀 排位 4ban 界面",
    "王者荣耀 排位 6ban 界面",
    "王者荣耀 王者局 禁用英雄 截图",
    "王者荣耀 星耀 禁用英雄 截图",
]


def new_session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9",
                      "Referer": "https://image.baidu.com/"})
    try:
        s.get("https://image.baidu.com/", timeout=20)
    except Exception:  # noqa: BLE001
        pass
    return s


def search(s: requests.Session, query: str, pages: int) -> list[dict]:
    out: list[dict] = []
    for page in range(pages):
        pn = page * 30
        params = {"tn": "resultjson_com", "ipn": "rj", "word": query, "pn": pn,
                  "rn": 30, "ie": "utf-8", "queryWord": query}
        ok = False
        for attempt in range(3):
            try:
                r = s.get("https://image.baidu.com/search/acjson?" + urllib.parse.urlencode(params), timeout=25)
                j = r.json()
                if j.get("antiFlag"):
                    time.sleep(2 + attempt * 3)
                    continue
                ok = True
                break
            except Exception:  # noqa: BLE001
                time.sleep(1.5 + attempt * 2)
        if not ok:
            print(f"  [search blocked/failed] {query} pn={pn}", flush=True)
            break
        items = [d for d in (j.get("data") or []) if isinstance(d, dict) and (d.get("thumbURL") or d.get("replaceUrl"))]
        for d in items:
            ru = (d.get("replaceUrl") or [{}])[0]
            out.append({
                "query": query,
                "title": re.sub(r"<[^>]+>", "", str(d.get("fromPageTitleEnc") or ""))[:120],
                "thumb": d.get("thumbURL") or "",
                "orig": ru.get("ObjURL") or ru.get("ObjUrl") or "",
                "page": ru.get("FromURL") or ru.get("FromUrl") or d.get("fromURLHost") or "",
                "decl_w": int(d.get("width") or 0), "decl_h": int(d.get("height") or 0),
                "key": hashlib.md5(str(d.get("thumbURL") or d.get("middleURL") or "").encode()).hexdigest()[:16],
            })
        time.sleep(random.uniform(0.35, 0.8))
    return out


def download_one(item: dict, raw_dir: Path) -> dict | None:
    dst = raw_dir / f"{item['key']}.jpg"
    headers = {"User-Agent": UA, "Referer": item.get("page") or "https://image.baidu.com/",
               "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8"}
    for url in [item.get("orig"), item.get("thumb")]:
        if not url:
            continue
        try:
            r = requests.get(url, headers=headers, timeout=18)
            if r.status_code != 200 or len(r.content) < 10_000:
                continue
            arr = np.frombuffer(r.content, dtype=np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if img is None:
                continue
            h, w = img.shape[:2]
            if w < 480 or h < 240 or w * h < 200_000:
                continue
            if not dst.exists():
                ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
                if ok:
                    buf.tofile(str(dst))
            meta = dict(item)
            meta.update({"file": dst.name, "w": w, "h": h, "src": "orig" if url == item.get("orig") else "thumb"})
            return meta
        except Exception:  # noqa: BLE001
            continue
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--pages", type=int, default=4)
    ap.add_argument("--queries", default="")
    ap.add_argument("--workers", type=int, default=10)
    ap.add_argument("--limit", type=int, default=3000)
    args = ap.parse_args()

    out = Path(args.out)
    raw = out / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    meta_path = out / "raw_meta.jsonl"
    seen = set()
    if meta_path.exists():
        for line in meta_path.read_text(encoding="utf-8").splitlines():
            try:
                seen.add(json.loads(line)["key"])
            except Exception:  # noqa: BLE001
                pass
    queries = [q.strip() for q in args.queries.split("|") if q.strip()] if args.queries else QUERIES
    s = new_session()
    todo: list[dict] = []
    for q in queries:
        items = search(s, q, args.pages)
        added = 0
        for it in items:
            if it["key"] in seen:
                continue
            seen.add(it["key"])
            todo.append(it)
            added += 1
        print(f"  [{q}] raw {len(items)} new {added} (accum {len(todo)})", flush=True)
        if len(todo) >= args.limit:
            todo = todo[:args.limit]
            print("  hit limit, stop searching", flush=True)
            break

    done = 0
    with cf.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(download_one, it, raw): it for it in todo}
        for fut in cf.as_completed(futs):
            meta = fut.result()
            if not meta:
                continue
            with meta_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(meta, ensure_ascii=False) + "\n")
            done += 1
            if done % 50 == 0:
                print(f"  downloaded {done}/{len(todo)}", flush=True)
    print(f"done: new downloaded {done}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
