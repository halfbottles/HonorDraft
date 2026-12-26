#!/usr/bin/env python3
"""构建 100 条 BP 界面测试用例集（本地测试资产，不随 App 分发、不提交到仓库）。

组成（共 100）：
  A. 9 条真实 BP 禁用阶段截图（本轮网络检索去重后的当前版本 UI 截图，含不同分辨率/裁剪）
  B. 41 条布局重建界面：以真实截图为底图，擦除禁用圆头像后，把 134 位官方头像模板按真实
     布局（敌方 5 + 我方 5，居中排布、红/蓝描边）重新合成，随机英雄组合与不同禁用进度
  C. 50 条摄像头退化用例：对 A/B 的全部 50 个基座各施加一次透视/旋转/亮度/模糊/噪点/
     高光/JPEG 退化，坐标真值按单应矩阵同步变换

每条用例在 manifest.json 中记录：来源分类、底图、变换参数、图像尺寸、真值圆头像坐标与英雄名。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from avatar_match import (  # noqa: E402
    AvatarMatcher, _crop_stats, _is_blank_slot, analyze, detect_circles, imread_u8,
)
from camera_sim import camera_transform, photometric  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = Path(r"C:\Users\guhoo\WorkBuddy\2026-12-25-09-34-16\bp_testset")
IMG_DIR = Path(r"C:\Users\guhoo\WorkBuddy\2026-12-25-09-34-16\searched-images")

GT_ROWS = {
    "A_full_5v5": [["庄周", "刘邦", "敖隐", "墨子", "朵莉亚"],
                   ["刘邦", "朵莉亚", "嫦娥", "明世隐", "盾山"]],
    "B_3v3": [["东皇太一", "大司命", "明世隐"],
              ["朵莉亚", "东皇太一", "刘备"]],
    "C_9": [["大司命", "澜", "马超", "庄周"],
            ["大司命", "诸葛亮", "庄周", "阿轲", "马超"]],
}

# (searched-images 文件名关键字, 内容真值 key, 是否为现有 bp_eval_circles.json 的真值文件)
REAL_SPECS = [
    ("3af96618_1.png", "A_full_5v5", True),
    ("084e4ed9_2.png", "A_full_5v5", False),
    ("f68eec97_2.jpg", "A_full_5v5", False),
    ("27a84212_3.png", "B_3v3", True),
    ("3488d91e_3.png", "B_3v3", False),
    ("60a931a8_4.jpg", "C_9", True),
    ("788fb7dd_4.jpg", "C_9", False),
    ("2441b02a_1.png", "C_9", False),
    ("768502b7_2.png", "C_9", False),
]

TOP_Y, BOT_Y, CENTER_X, RADIUS = 152.0, 280.0, 471.0, 27.0
SPACING = {1: 0.0, 2: 94.0, 3: 91.0, 4: 94.0, 5: 74.0}
RING_RGB = {"top": (192, 82, 96), "bot": (40, 134, 194)}  # 敌方禁用红环 / 我方禁用蓝环
RIM_RGB = (26, 22, 34)


def find_file(key: str) -> Path:
    hits = [p for p in IMG_DIR.iterdir() if key in p.name and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")]
    if not hits:
        raise FileNotFoundError(key)
    return hits[0]


def load_avatar(name: str, index: dict) -> np.ndarray:
    for meta in index.values():
        if meta["name"] == name:
            img = imread_u8(REPO_ROOT / meta["file"])
            if img is None:
                raise FileNotFoundError(meta["file"])
            return img
    raise KeyError(f"avatar not found: {name}")


# ---------------------------------------------------------------- A. 真实截图
def build_real_cases(matcher: AvatarMatcher, index: dict, out_img: Path) -> list[dict]:
    cans = json.loads((REPO_ROOT / "tools" / "bp_eval_circles.json").read_text(encoding="utf-8"))
    canon = {}
    for fname, pts in cans.items():
        for short in ("3af96618_1", "27a84212_3", "60a931a8_4"):
            if short in fname:
                canon[short] = pts
    cases = []
    for i, (key, gt_key, is_canon) in enumerate(REAL_SPECS, 1):
        path = find_file(key)
        img = imread_u8(path)
        h, w = img.shape[:2]
        rows = GT_ROWS[gt_key]
        if is_canon:
            pts = [dict(p) for p in canon[key.rsplit(".", 1)[0]]]
        else:
            # 非规范真值文件：用圆检测结果对齐「人工判定的英雄名行」，只借圆心坐标，名字仍来自人工标注。
            # 不直接用 analyze() 的过滤结果：匹配阈值会把边缘/模糊头像（如 3v3 的刘备）滤掉导致数量对不上；
            # 改为 detect_circles 原始圆 − 空禁用位（低亮度/低色度方差的占位图标）。
            cands = []
            for c in detect_circles(img):
                luma_std, a_std, b_std, _ = _crop_stats(img, c["x"], c["y"], c["r"], 0.80)
                if not _is_blank_slot(luma_std, a_std, b_std, 20.0):
                    cands.append(c)
            dets = sorted(cands, key=lambda c: (0 if c["y"] < h * 0.5 else 1, c["x"]))
            need = sum(len(r) for r in rows)
            if len(dets) != need:
                raise RuntimeError(f"{key}: 检测到 {len(dets)} 个有效圆，真值 {need} 个，无法自动对齐坐标")
            pts, k = [], 0
            for row in rows:
                for name in row:
                    d = dets[k]
                    k += 1
                    pts.append({"x": float(d["x"]), "y": float(d["y"]), "r": float(d["r"]), "name": name})
        cid = f"case_{i:03d}"
        out_name = f"{cid}_real_{path.stem.split('_')[-2]}_{path.suffix[1:]}"
        shutil.copyfile(path, out_img / out_name)
        cases.append({
            "id": cid, "category": "real", "base": None, "transform": "none",
            "image": f"images/{out_name}", "width": w, "height": h,
            "source_file": path.name,
            "labels": [{"name": p["name"], "x": round(p["x"], 1), "y": round(p["y"], 1), "r": round(p["r"], 1)} for p in pts],
        })
    return cases


# ---------------------------------------------------------------- B. 布局重建界面
def build_clean_base() -> np.ndarray:
    """取 945x434 真实禁用截图为底图，擦除 10 个圆头像，保留真实 UI 边框/文字/左右玩家列。"""
    path = find_file("3af96618_1.png")
    img = imread_u8(path).copy()
    h, w = img.shape[:2]
    mask = np.zeros((h, w), np.uint8)
    for cy, cx, n in ((TOP_Y, CENTER_X, 5), (BOT_Y, CENTER_X, 5)):
        span = SPACING[n] * (n - 1) / 2
        for k in range(n):
            cv2.circle(mask, (int(round(cx - span + k * SPACING[n])), int(round(cy))), int(RADIUS) + 11, 255, -1)
    clean = cv2.inpaint(img, mask, 15, cv2.INPAINT_TELEA)
    blur = cv2.GaussianBlur(clean, (0, 0), 9)
    m2 = cv2.GaussianBlur(mask.astype(np.float32) / 255, (0, 0), 6)[..., None]
    return (clean.astype(np.float32) * (1 - m2) + blur.astype(np.float32) * m2).astype(np.uint8)


def draw_avatar_circle(canvas: np.ndarray, cx: float, cy: float, r: float,
                       avatar_bgr: np.ndarray, ring_rgb: tuple[int, int, int]) -> None:
    """按真实禁用圆头像样式绘制：深色外圈 + 红/蓝细环 + 圆形头像。"""
    cx_i, cy_i = int(round(cx)), int(round(cy))
    # 外圈深色边 + 柔和阴影
    cv2.circle(canvas, (cx_i, cy_i), int(round(r + 3)), RIM_RGB, 2, cv2.LINE_AA)
    cv2.circle(canvas, (cx_i, cy_i), int(round(r + 1)), RIM_RGB, -1, cv2.LINE_AA)
    # 彩环
    ring_bgr = ring_rgb[::-1]
    cv2.circle(canvas, (cx_i, cy_i), int(round(r)), ring_bgr, -1, cv2.LINE_AA)
    # 头像圆盘
    inner = r - 2.6
    d = int(round(inner * 2))
    art = cv2.resize(avatar_bgr, (d, d), interpolation=cv2.INTER_AREA)
    pad = 3
    patch = np.zeros((d + pad * 2, d + pad * 2, 3), np.float32)
    pmask = np.zeros((d + pad * 2, d + pad * 2), np.float32)
    cv2.circle(pmask, (d // 2 + pad, d // 2 + pad), d // 2, 1.0, -1, cv2.LINE_AA)
    patch[pad:pad + d, pad:pad + d] = art.astype(np.float32)
    x0, y0 = cx_i - (d // 2 + pad), cy_i - (d // 2 + pad)
    x1, y1 = x0 + patch.shape[1], y0 + patch.shape[0]
    h, w = canvas.shape[:2]
    cx0, cy0, cx1, cy1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    if cx1 <= cx0 or cy1 <= cy0:
        return
    sub_p = patch[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0]
    sub_m = pmask[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0][..., None]
    roi = canvas[cy0:cy1, cx0:cx1].astype(np.float32)
    canvas[cy0:cy1, cx0:cx1] = (roi * (1 - sub_m) + sub_p * sub_m).astype(np.uint8)


def build_composite_cases(index: dict, out_img: Path, rng: np.random.Generator, count: int = 41) -> list[dict]:
    base = build_clean_base()
    h, w = base.shape[:2]
    all_names = sorted({m["name"] for m in index.values()})
    avatar_cache = {n: load_avatar(n, index) for n in all_names}
    ks = list(range(1, 11)) * (count // 10) + list(range(1, count % 10 + 1))
    rng.shuffle(ks)
    cases = []
    for i in range(count):
        cid = f"case_{10 + i:03d}"
        canvas = base.copy()
        k = int(ks[i])
        lo, hi = max(0, k - 5), min(5, k)
        top_n = int(rng.integers(lo, hi + 1))
        bot_n = k - top_n
        chosen_top = list(rng.choice(all_names, size=top_n, replace=False)) if top_n else []
        pool_bot = [n for n in all_names if n not in chosen_top] if rng.random() < 0.85 else all_names
        chosen_bot = list(rng.choice(pool_bot, size=bot_n, replace=False)) if bot_n else []
        labels = []
        for row_key, names, cy, ring in (("top", chosen_top, TOP_Y, RING_RGB["top"]),
                                         ("bot", chosen_bot, BOT_Y, RING_RGB["bot"])):
            n = len(names)
            if not n:
                continue
            span = SPACING[n] * (n - 1) / 2
            for j, name in enumerate(names):
                cx = CENTER_X - span + j * SPACING[n] + rng.uniform(-1.5, 1.5)
                yy = cy + rng.uniform(-1.5, 1.5)
                rr = RADIUS + rng.uniform(-1.5, 1.0)
                draw_avatar_circle(canvas, cx, yy, rr, avatar_cache[name], ring)
                labels.append({"name": name, "x": round(cx, 1), "y": round(yy, 1), "r": round(rr, 1)})
        # 40% 重建界面放大到 1280x588，覆盖不同分辨率
        if rng.random() < 0.4:
            scale = 1280 / w
            canvas = cv2.resize(canvas, (1280, int(round(h * scale))), interpolation=cv2.INTER_CUBIC)
            labels = [{"name": p["name"], "x": round(p["x"] * scale, 1), "y": round(p["y"] * scale, 1),
                       "r": round(p["r"] * scale, 1)} for p in labels]
        fh, fw = canvas.shape[:2]
        out_name = f"{cid}_composite_{k}ban.png"
        cv2.imencode(".png", canvas)[1].tofile(str(out_img / out_name))
        cases.append({
            "id": cid, "category": "composite", "base": None, "transform": f"layout k={k} ({top_n}+{bot_n})",
            "image": f"images/{out_name}", "width": fw, "height": fh,
            "source_file": "3af96618_1.png(clean base)",
            "labels": sorted(labels, key=lambda p: (p["y"] // 60, p["x"])),
        })
    return cases


# ---------------------------------------------------------------- C. 摄像头退化
def warp_labels(labels: list[dict], H: np.ndarray, w: int, h: int) -> list[dict]:
    pts = np.float32([[p["x"], p["y"]] for p in labels]).reshape(-1, 1, 2)
    warped = cv2.perspectiveTransform(pts, H).reshape(-1, 2)
    out = []
    for p, (x, y) in zip(labels, warped):
        q = cv2.perspectiveTransform(np.float32([[[p["x"] + p["r"], p["y"]]]]), H)[0][0]
        r2 = float(np.hypot(q[0] - x, q[1] - y))
        out.append({"name": p["name"], "x": round(float(x), 1), "y": round(float(y), 1), "r": round(r2, 1)})
    return out


def build_derived_cases(base_cases: list[dict], out_dir: Path, out_img: Path,
                        rng: np.random.Generator) -> list[dict]:
    derived = []
    n = 0
    for base in base_cases:
        n += 1
        cid = f"case_{50 + n:03d}"
        img = imread_u8(out_dir / base["image"])
        h, w = img.shape[:2]
        defect = bool(rng.random() < 0.28)
        warped, H = camera_transform(img, rng)
        degraded = photometric(warped, rng, defect)
        fh, fw = degraded.shape[:2]
        labels = warp_labels(base["labels"], H, w, h)
        sx, sy = fw / w, fh / h
        labels = [{"name": p["name"], "x": round(p["x"] * sx, 1), "y": round(p["y"] * sy, 1),
                   "r": round(p["r"] * (sx + sy) / 2, 1)} for p in labels]
        out_name = f"{cid}_derived_{'defect' if defect else 'camera'}.jpg"
        cv2.imencode(".jpg", degraded, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tofile(str(out_img / out_name))
        derived.append({
            "id": cid, "category": "derived", "base": base["id"],
            "transform": "camera_defect" if defect else "camera_mild",
            "image": f"images/{out_name}", "width": fw, "height": fh,
            "source_file": base.get("source_file"),
            "labels": labels,
        })
    return derived


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--seed", type=int, default=20261226)
    args = ap.parse_args()

    out = Path(args.out)
    if out.exists():
        shutil.rmtree(out)
    (out / "images").mkdir(parents=True)
    rng = np.random.default_rng(args.seed)

    matcher = AvatarMatcher()
    index = json.loads((REPO_ROOT / "assets" / "avatar_index.json").read_text(encoding="utf-8"))

    real = build_real_cases(matcher, index, out / "images")
    composite = build_composite_cases(index, out / "images", rng, count=41)
    bases = real + composite
    derived = build_derived_cases(bases, out, out / "images", rng)
    cases = bases + derived
    assert len(cases) == 100, len(cases)

    manifest = {
        "schema": 1,
        "note": "本地测试用例集，仅用于识别算法回归；图片版权归原出处/腾讯所有，不随 App 分发。",
        "counts": {"total": len(cases), "real": len(real), "composite": len(composite), "derived": len(derived)},
        "cases": cases,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"testset -> {out}  total={len(cases)} real={len(real)} composite={len(composite)} derived={len(derived)}")
    for c in cases[:3]:
        print(" ", c["id"], c["category"], c["width"], c["height"], len(c["labels"]), "labels")
    return 0


if __name__ == "__main__":
    sys.exit(main())
