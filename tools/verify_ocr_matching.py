# -*- coding: utf-8 -*-
"""验证 Vision OCR 文本清洗与英雄名容错匹配逻辑（与 Swift VisionRecognizer.swift 同构）。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from verify_recommender import load_catalog  # noqa: E402

NOISE_WORDS = ["禁用", "己方", "我方", "敌方", "对手", "已选", "选将", "待选", "阵营", "王者", "峡谷", "对局", "时间", "VS", "vs"]


def edit_distance(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + (0 if ca == cb else 1))
        prev = curr
    return prev[-1]


def clean(raw):
    for w in NOISE_WORDS:
        raw = raw.replace(w, "")
    return "".join(ch for ch in raw if "\u4e00" <= ch <= "\u9fff" or "\u3400" <= ch <= "\u4dbf")


def match_hero(raw, heroes):
    s = clean(raw)
    if not s:
        return None
    for h in heroes:
        if h["name"] == s:
            return h
    for h in heroes:
        if len(h["name"]) >= 2 and h["name"] in s:
            return h
    if len(s) >= 2:
        best, best_d = None, 2
        for h in heroes:
            if abs(len(h["name"]) - len(s)) <= 1:
                d = edit_distance(s, h["name"])
                if d < best_d:
                    best, best_d = h, d
        if best_d <= 1:
            return best
    return None


def main():
    d, _ = load_catalog()
    cases = [
        ("云缨", "yunying"),
        ("禁用 大禹", "dayu"),
        ("己方·张飞", "zhangfei"),
        ("敌方 海月", "haiyue"),
        ("王昭郡", "zhaojun"),
        ("公孙离", "gongsunli"),
        ("T0 狄仁杰", "direnjie"),
        ("少司缘", "shaosiyuan"),
        ("百里守约", "shouyue"),
        ("欢迎进入王者荣耀", None),
        ("...", None),
    ]
    for raw, expected in cases:
        got = match_hero(raw, d["heroes"])
        got_id = got["id"] if got else None
        status = "OK " if got_id == expected else "FAIL"
        print("%s  %-14s -> %-12s (期望 %s)" % (status, raw, got_id, expected))
        assert got_id == expected, "OCR 匹配失败: %s" % raw
    print("\nOCR 文本匹配校验全部通过（%d 个样本）" % len(cases))
    return 0


if __name__ == "__main__":
    sys.exit(main())
