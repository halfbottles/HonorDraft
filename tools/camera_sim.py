#!/usr/bin/env python3
"""模拟摄像头拍摄 BP 屏幕的退化：透视/旋转/缩放抖动 + 亮度伽马 + 模糊 + 噪点 + 高光 + JPEG。

供 eval_temporal.py（连续增强评测）与 build_testset.py（100 条测试用例生成）共用。
"""
from __future__ import annotations

import cv2
import numpy as np


def camera_transform(img: np.ndarray, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """生成相机拍摄退化画面，返回 (画面, 原图→新图的 3x3 单应矩阵)。"""
    h, w = img.shape[:2]
    # 轻微透视 + 旋转 + 缩放 + 平移
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    scale = rng.uniform(0.95, 1.05)
    ang = np.deg2rad(rng.uniform(-1.3, 1.3))
    cx, cy = w / 2, h / 2
    ca, sa = np.cos(ang) * scale, np.sin(ang) * scale
    dx, dy = rng.uniform(-0.02, 0.02) * w, rng.uniform(-0.02, 0.02) * h
    base = np.array([[ca, -sa, cx - ca * cx + sa * cy + dx],
                     [sa, ca, cy - sa * cx - ca * cy + dy],
                     [0, 0, 1]], np.float32)
    warped_quad = cv2.perspectiveTransform(src.reshape(-1, 1, 2), base).reshape(-1, 2)
    # 四角再各自抖动 ±1.2%（模拟屏幕平面与镜头不完全平行）
    jit = rng.uniform(-0.012, 0.012, size=(4, 2)) * np.float32([w, h])
    dst = warped_quad + jit
    H = cv2.getPerspectiveTransform(src, dst.astype(np.float32))
    out = cv2.warpPerspective(img, H, (w, h), borderMode=cv2.BORDER_REPLICATE)
    return out, H


def photometric(out: np.ndarray, rng: np.random.Generator, defect: bool) -> np.ndarray:
    h, w = out.shape[:2]
    img = out.astype(np.float32)
    # 亮度/对比度/伽马
    alpha = rng.uniform(0.86, 1.12)
    gamma = rng.uniform(0.88, 1.12)
    img = 255.0 * np.power(np.clip(img * alpha / 255.0, 0, 1), gamma)
    # 轻微色偏
    img[..., 0] *= rng.uniform(0.96, 1.04)
    img[..., 2] *= rng.uniform(0.96, 1.04)
    img = np.clip(img, 0, 255).astype(np.uint8)
    # 运动/失焦模糊：普通帧轻模糊，缺陷帧重模糊
    sigma = rng.uniform(2.0, 3.0) if defect else rng.uniform(0.0, 1.1)
    if defect and rng.random() < 0.5:
        k = int(rng.integers(7, 15)) | 1
        ker = np.zeros((k, k), np.float32)
        ker[k // 2, :] = 1.0 / k
        M = cv2.getRotationMatrix2D((k / 2, k / 2), rng.uniform(0, 180), 1.0)
        ker = cv2.warpAffine(ker, M, (k, k))
        img = cv2.filter2D(img, -1, ker / ker.sum())
    elif sigma > 0.1:
        img = cv2.GaussianBlur(img, (0, 0), sigma)
    # 传感器噪点
    noise = rng.normal(0, rng.uniform(1.0, 4.0), img.shape).astype(np.float32)
    img = np.clip(img.astype(np.float32) + noise, 0, 255).astype(np.uint8)
    if defect and rng.random() < 0.5:
        # 屏幕高光遮挡局部
        rw, rh = int(w * rng.uniform(0.12, 0.22)), int(h * rng.uniform(0.10, 0.20))
        x0, y0 = int(rng.uniform(0.2, 0.75) * w), int(rng.uniform(0.2, 0.7) * h)
        overlay = np.full((rh, rw, 3), 235, np.uint8)
        roi = img[y0:y0 + rh, x0:x0 + rw]
        if roi.shape[:2] == overlay.shape[:2]:
            img[y0:y0 + rh, x0:x0 + rw] = cv2.addWeighted(roi, 0.35, overlay, 0.65, 0)
    # 降采样 + JPEG
    scale = rng.uniform(0.72, 1.0)
    small = cv2.resize(img, (max(320, int(w * scale)), max(200, int(h * scale))), interpolation=cv2.INTER_AREA)
    q = int(rng.uniform(55, 92))
    ok, enc = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, q])
    if ok:
        img = cv2.imdecode(enc, cv2.IMREAD_COLOR)
    return img


