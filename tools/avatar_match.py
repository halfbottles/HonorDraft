#!/usr/bin/env python3
"""本地头像模板匹配原型（PC 侧验证，用于移植到 iOS Vision / CoreImage）。

流程：
1. 用霍夫圆检测 BP 画面中的圆形头像，按多档 param2 聚类去重；
2. 取圆内区域（半径 0.84R，避开边框）归一化到 64x64 圆形掩码；
3. 与 assets/avatars 下 134 位英雄官方头像计算组合相似度：
   - HSV 二维直方图相关性（全局配色）
   - 4x4 空间 Lab 均值网格距离（人脸/发色布局）
   - 低频像素相关性（轮廓结构）
4. 输出 Top-K 候选、置信度、margin，以及按上下排/边框色推断的禁用归属。

纯本地视觉计算：不读取游戏内存、不注入、不发送任何控制指令。
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
INDEX_PATH = ROOT / "assets" / "avatar_index.json"
SIZE = 64
LOW = 32

YY, XX = np.mgrid[0:SIZE, 0:SIZE]
DISC = ((XX - SIZE / 2) ** 2 + (YY - SIZE / 2) ** 2 <= (SIZE / 2 * 0.96) ** 2).astype(np.uint8)
DISC_BOOL = DISC.astype(bool)
LOW_DISC = cv2.resize(DISC, (LOW, LOW), interpolation=cv2.INTER_AREA).astype(bool)


def imread_u8(path) -> np.ndarray:
    """兼容中文路径的 OpenCV 读图。"""
    return cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)


def circle_crop(img: np.ndarray, x: float, y: float, r: float, ratio: float = 0.84) -> np.ndarray:
    ri = max(4, int(round(r * ratio)))
    x, y = int(round(x)), int(round(y))
    h, w = img.shape[:2]
    x0, y0 = max(0, x - ri), max(0, y - ri)
    x1, y1 = min(w, x + ri), min(h, y + ri)
    patch = img[y0:y1, x0:x1]
    if patch.size == 0:
        return np.zeros((SIZE, SIZE, 3), np.uint8)
    return cv2.resize(patch, (SIZE, SIZE), interpolation=cv2.INTER_AREA)


def feature(im: np.ndarray):
    """返回 (4x4 Lab 网格均值, HSV 2D 直方图, 32x32 低频 Lab 向量)。"""
    lab = cv2.cvtColor(im, cv2.COLOR_BGR2LAB).astype(np.float32)
    grid = np.empty(48, np.float32)
    for gy in range(4):
        for gx in range(4):
            cell = lab[gy * 16:(gy + 1) * 16, gx * 16:(gx + 1) * 16]
            m = DISC_BOOL[gy * 16:(gy + 1) * 16, gx * 16:(gx + 1) * 16]
            idx = (gy * 4 + gx) * 3
            grid[idx:idx + 3] = cell[m].mean(axis=0) if m.any() else 0
    hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], DISC, [24, 16], [0, 180, 0, 256])
    cv2.normalize(hist, hist)
    blur = cv2.GaussianBlur(lab, (0, 0), 2.2)
    low = cv2.resize(blur, (LOW, LOW), interpolation=cv2.INTER_AREA)
    vec = low[LOW_DISC].ravel()
    vec = (vec - vec.mean()) / (vec.std() + 1e-5)
    return grid, hist, vec


def similarity(a, b) -> tuple[float, float, float, float]:
    g1, h1, v1 = a
    g2, h2, v2 = b
    hist_corr = float(cv2.compareHist(h1, h2, cv2.HISTCMP_CORREL))
    grid_dist = float(np.linalg.norm(g1 - g2) / np.sqrt(len(g1)))
    grid_sim = float(np.clip(1 - grid_dist / 42.0, -1, 1))
    pix_corr = float(np.mean(v1 * v2))
    total = 0.45 * hist_corr + 0.35 * grid_sim + 0.20 * pix_corr
    return total, hist_corr, grid_sim, pix_corr


class AvatarMatcher:
    def __init__(self, index_path: Path = INDEX_PATH):
        self.index = json.loads(index_path.read_text(encoding="utf-8"))
        self.templates = {}
        self.features = {}
        for lid, meta in self.index.items():
            im = cv2.resize(imread_u8(ROOT / meta["file"]), (SIZE, SIZE), interpolation=cv2.INTER_AREA)
            self.templates[lid] = im
            self.features[lid] = feature(im)

    def match(self, crop: np.ndarray, topk: int = 5):
        f = feature(crop)
        scored = []
        for lid, tf in self.features.items():
            total, hist_corr, grid_sim, pix_corr = similarity(f, tf)
            scored.append((total, lid, self.index[lid]["name"], hist_corr, grid_sim, pix_corr))
        scored.sort(reverse=True)
        out = []
        for total, lid, name, hc, gs, pc in scored[:topk]:
            out.append({
                "id": lid, "name": name, "score": round(total, 4),
                "hist": round(hc, 3), "grid": round(gs, 3), "pixel": round(pc, 3),
            })
        margin = scored[0][0] - scored[1][0] if len(scored) > 1 else 1.0
        return out, round(margin, 4)


def ring_color(img: np.ndarray, x: float, y: float, r: float) -> tuple[str, float]:
    """采样圆周边缘，判断红/蓝/无明确色环。"""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    h, w = hsv.shape[:2]
    red = blue = total = 0
    for frac in (0.94, 0.99, 1.04):
        for k in range(24):
            ang = k * np.pi / 12
            px = int(round(x + r * frac * np.cos(ang)))
            py = int(round(y + r * frac * np.sin(ang)))
            if 0 <= px < w and 0 <= py < h:
                H, S, V = int(hsv[py, px, 0]), int(hsv[py, px, 1]), int(hsv[py, px, 2])
                total += 1
                if S > 70 and V > 60 and (H < 14 or H > 168):
                    red += 1
                elif S > 70 and V > 60 and 90 <= H <= 132:
                    blue += 1
    rf, bf = red / max(total, 1), blue / max(total, 1)
    if rf >= 0.22 and rf > bf:
        return "red", round(rf, 2)
    if bf >= 0.22:
        return "blue", round(bf, 2)
    return "none", round(max(rf, bf), 2)


def refine_radius(img: np.ndarray, x: float, y: float, r: float) -> float:
    """在圆周上计算梯度能量，修正霍夫圆半径偏差（典型 ±5px）。"""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    mag = cv2.magnitude(gx, gy)
    h, w = mag.shape
    best_r, best_e = r, -1.0
    for cand in np.arange(max(12, r * 0.82), min(r * 1.38, min(w, h) * 0.13), 1.0):
        vals = []
        for k in range(36):
            ang = k * np.pi / 18
            px = int(round(x + cand * np.cos(ang)))
            py = int(round(y + cand * np.sin(ang)))
            if 0 <= px < w and 0 <= py < h:
                vals.append(mag[py, px])
        energy = float(np.mean(vals)) if vals else 0
        if energy > best_e:
            best_e, best_r = energy, cand
    return best_r


def detect_circles(img: np.ndarray, roi: tuple[float, float, float, float] = (0.22, 0.10, 0.78, 0.90),
                   min_r_frac: float = 0.045, max_r_frac: float = 0.105,
                   require_ring: bool = False, refine: bool = False,
                   param1: float = 200.0, param2: float = 0.7, dp: float = 1.5,
                   min_dist_frac: float = 0.036, **_legacy) -> list[dict]:
    """霍夫圆检测（HOUGH_GRADIENT_ALT）+ 同心圆去重 + ROI 过滤。

    为什么用 ALT：旧的多档 HOUGH_GRADIENT 在相机退化帧（降采样到 320-700px、轻模糊）
    上半径估计漂移 15%-25%，圆心偶尔偏 3-8px，导致裁切错位、匹配分掉到阈值以下；
    ALT 用归一化梯度 + 圆形完美度，半径/圆心误差基本在 1-3px 内，且更快。
    ALT 对同一头像可能给出内圈/外圈两个同心圆（半径约差 25%），这里按圆心邻近聚类，
    簇内取半径中位数对应的那个候选，避免同一头像被重复计为两次识别。
    """
    h, w = img.shape[:2]
    gray = cv2.medianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), 5)
    r_min = max(4, int(min(w, h) * min_r_frac))
    r_max = max(r_min + 2, int(min(w, h) * max_r_frac))
    cs = cv2.HoughCircles(
        gray, cv2.HOUGH_GRADIENT_ALT, dp=dp,
        minDist=max(24, int(w * min_dist_frac)), param1=param1, param2=param2,
        minRadius=r_min, maxRadius=r_max,
    )
    if cs is None:
        return []
    clusters: list[list[tuple[float, float, float]]] = []
    for x, y, r in [(float(a), float(b), float(c)) for a, b, c in cs[0]]:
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
    x0, y0, x1, y1 = roi[0] * w, roi[1] * h, roi[2] * w, roi[3] * h
    out = []
    for cl in clusters:
        rs = sorted(p[2] for p in cl)
        med = rs[len(rs) // 2]
        x, y, r = min(cl, key=lambda p: abs(p[2] - med))
        if not (x0 <= x <= x1 and y0 <= y <= y1):
            continue
        color, strength = ring_color(img, x, y, r)
        if require_ring and color == "none":
            continue
        out.append({"x": round(x, 1), "y": round(y, 1), "r": round(r, 1),
                    "ring": color, "ring_strength": strength, "votes": 1})
    # 按行分组后从左到右排序，便于对应禁用/己方排
    out.sort(key=lambda c: (round(c["y"] / (0.06 * h)), c["x"]))
    return out


def _crop_stats(img: np.ndarray, x: float, y: float, r: float, crop_ratio: float):
    """返回 (luma_std, a_std, b_std) 与裁切图；用于空位/文字区过滤。"""
    crop = circle_crop(img, x, y, r, ratio=crop_ratio)
    lab = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB)
    L = lab[:, :, 0][DISC_BOOL].astype(np.float32)
    A = lab[:, :, 1][DISC_BOOL].astype(np.float32)
    B = lab[:, :, 2][DISC_BOOL].astype(np.float32)
    return float(L.std()), float(A.std()), float(B.std()), crop


def _is_blank_slot(luma_std: float, a_std: float, b_std: float,
                   min_luma_std: float, min_chroma_std: float = 3.0) -> bool:
    """空禁用位（圆环里只有一个「禁止」占位图标）亮度与色度方差都很低。

    实测空位：luma_std≈18、a_std≈2、b_std≈1；真实头像即使失焦/模糊：a_std 或 b_std ≥3.5。
    单看亮度方差会和模糊头像重叠（模糊头像可到 21），所以再叠加「a/b 通道方差同时很低」这一条。
    """
    if luma_std < min_luma_std:
        return True
    return a_std < min_chroma_std and b_std < min_chroma_std


def analyze(img: np.ndarray, matcher: AvatarMatcher,
            min_score: float = 0.50, min_margin: float = 0.045,
            min_luma_std: float = 20.0, crop_ratio: float = 0.84,
            refine: bool = True, refine_offsets: tuple[float, ...] = (-3.0, -1.5, 0.0, 1.5, 3.0),
            refine_drs: tuple[float, ...] = (-2.0, 0.0, 2.0),
            **kwargs) -> list[dict]:
    """检测 + 匹配 + 置信度/纹理过滤（剔除空禁用位、文字区等误检）。

    默认阈值随 ALT 圆定位一起标定（见 tools/run_testset.py 的 100 条回归集）：
    ALT 半径通常比真实头像圆外沿大 10%-20%，裁切比例 0.80 正好落在头像面内。
    refine=True 时对每个圆心做 ±2px 平移、±1px 半径的局部搜索（与 iOS 端 HeroAvatarMatcher
    的局部搜索一致），按 score + 0.5*margin 选最优位置：相机退化帧上圆定位差 1-2px 就会让
    易混头像（刘备/蚩奼、庄周/少司缘）翻盘，局部搜索能明显把票拉回正确英雄。
    """
    circles = detect_circles(img, **kwargs)
    results = []
    for c in circles:
        offsets = refine_offsets if refine else (0.0,)
        drs = refine_drs if refine else (0.0,)
        best = None
        for dy in offsets:
            for dx in offsets:
                for dr in drs:
                    px, py, pr = c["x"] + dx, c["y"] + dy, c["r"] + dr
                    luma_std, a_std, b_std, crop = _crop_stats(img, px, py, pr, crop_ratio)
                    if _is_blank_slot(luma_std, a_std, b_std, min_luma_std):
                        continue
                    top, margin = matcher.match(crop, topk=3)
                    key = top[0]["score"] + 0.5 * margin
                    if best is None or key > best[0]:
                        best = (key, {"x": round(px, 1), "y": round(py, 1), "r": round(pr, 1),
                                      "ring": c["ring"], "ring_strength": c["ring_strength"],
                                      "votes": c.get("votes", 1), "top": top, "margin": margin,
                                      "luma_std": round(luma_std, 1)})
        if best is None:
            continue
        r = best[1]
        if r["top"][0]["score"] < min_score or r["margin"] < min_margin:
            continue
        results.append(r)
    return results


def main(argv=None):
    argv = argv or sys.argv[1:]
    matcher = AvatarMatcher()
    paths = argv or sorted(
        glob.glob(r"C:\Users\guhoo\WorkBuddy\2026-12-25-09-34-16\searched-images\*.png")
        + glob.glob(r"C:\Users\guhoo\WorkBuddy\2026-12-25-09-34-16\searched-images\*.jpg")
    )
    for p in paths:
        img = imread_u8(p)
        res = analyze(img, matcher)
        print(f"=== {os.path.basename(p)} | {img.shape[1]}x{img.shape[0]} | circles={len(res)}")
        for i, r in enumerate(res, 1):
            t = r["top"][0]
            print(f"  {i:2d} ({r['x']:5.0f},{r['y']:5.0f}) r={r['r']:4.1f} ring={r['ring']:4s}({r['ring_strength']}) "
                  f"-> {t['name']:6s} {t['id']:14s} score={t['score']:.3f} margin={r['margin']:.3f} "
                  f"| 2nd {r['top'][1]['name']}({r['top'][1]['score']:.3f})")


if __name__ == "__main__":
    import glob
    main()
