# -*- coding: utf-8 -*-
"""与 Swift Recommender.swift 完全同构的参考实现，用于在 Windows 端验证评分逻辑。"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CATALOG_PATH = os.path.join(ROOT, "data", "heroes.json")
KEY_TAGS = [
    "frontline", "hardControl", "aoeControl", "protect", "magicDamage",
    "physicalDamage", "vision", "engage", "heal",
]


def load_catalog():
    with open(CATALOG_PATH, encoding="utf-8") as f:
        d = json.load(f)
    return d, {h["id"]: h for h in d["heroes"]}


def rank(d, by_id, draft, limit=8):
    excluded = set(draft["banned"]) | set(draft["ally"]) | set(draft["enemy"])
    ally_set = set(draft["ally"])
    ally_lanes = {l for aid in draft["ally"] for l in by_id[aid]["lanes"]}
    ally_tags = {t for aid in draft["ally"] for t in by_id[aid]["tags"]}
    enemy_tags = {t for eid in draft["enemy"] for t in by_id[eid]["tags"]}
    focus = draft.get("focusLane", "")

    out = []
    for h in d["heroes"]:
        if h["id"] in excluded:
            continue
        reasons = []
        cand = set(h["lanes"])
        if focus:
            if focus in cand:
                lane_score = 20.0 if focus in ally_lanes else 32.0
                reasons.append("可摇摆至目标分路" if focus in ally_lanes else "命中你指定的" + focus)
            else:
                lane_score = 0.0 if cand.issubset(ally_lanes) else 8.0
        else:
            open_lanes = cand - ally_lanes
            if open_lanes:
                lane_score = 32.0
                reasons.append("可补" + "/".join(sorted(open_lanes)) + "缺口")
            else:
                lane_score = 6.0
                reasons.append("分路已被己方覆盖，仅作摇摆")

        tier_score = {0: 16.0, 1: 11.0}.get(h["tier"], 6.0)
        win_score = max(0.0, min(8.0, (h["winRate"] - 50.0) / 5.0 * 8.0))
        power_score = tier_score + win_score
        reasons.append("T%d · 胜率 %.1f%%" % (h["tier"], h["winRate"]))

        explicit = [x for x in h["synergies"] if x in ally_set]
        synergy_score = min(10.0, len(explicit) * 5.0)
        for x in explicit[:2]:
            reasons.append("配合" + by_id[x]["name"])
        missing = set(KEY_TAGS) - ally_tags
        fill = [t for t in h["tags"] if t in missing]
        synergy_score += min(12.0, len(fill) * 3.0)
        for t in fill[:2]:
            reasons.append("补足" + d["tags"][t])

        counter_score = 0.0
        opponents = [e for e in draft["enemy"] if set(by_id[e]["lanes"]) & cand]
        direct = [e for e in opponents if e in h["counters"]]
        counter_score += min(10.0, len(direct) * 5.0)
        for e in direct[:2]:
            reasons.append("对位克制" + by_id[e]["name"])
        if "heal" in enemy_tags and "antiHeal" in h["tags"]:
            counter_score += 3.0
            reasons.append("反制敌方回复")
        if "dive" in enemy_tags and "antiDive" in h["tags"]:
            counter_score += 3.0
            reasons.append("反制敌方突进")
        counter_score = min(16.0, counter_score)

        mastery_score = 6.0 if h["id"] in draft.get("masteries", []) else 0.0
        if mastery_score:
            reasons.append("你的熟练英雄")

        total = lane_score + power_score + synergy_score + counter_score + mastery_score
        out.append({
            "hero": h, "lane": lane_score, "power": power_score,
            "synergy": synergy_score, "counter": counter_score,
            "mastery": mastery_score, "total": total, "reasons": reasons,
        })
    out.sort(key=lambda x: (-x["total"], -x["hero"]["winRate"]))
    return out[:limit]


def scenario(name, draft, d, by_id):
    print("\n=== %s ===" % name)
    for i, r in enumerate(rank(d, by_id, draft), 1):
        print("%d. %-5s %5.1f  [分路%4.0f 强度%4.1f 协同%4.0f 克制%4.0f 熟练%3.0f]  %s"
              % (i, r["hero"]["name"], r["total"], r["lane"], r["power"],
                 r["synergy"], r["counter"], r["mastery"], " · ".join(r["reasons"])))


def main():
    d, by_id = load_catalog()
    assert len(by_id) == len(d["heroes"]), "存在重复英雄 id"
    for h in d["heroes"]:
        for f in ("counters", "synergies"):
            assert all(x in by_id for x in h[f]), "无效引用 %s.%s" % (h["id"], f)
        assert all(l in d["lanes"] for l in h["lanes"]), "无效分路 %s" % h["id"]
        assert all(t in d["tags"] for t in h["tags"]), "无效标签 %s" % h["id"]
    print("数据校验通过：%d 位英雄，%d 个标签，全部引用有效" % (len(d["heroes"]), len(d["tags"])))

    scenario("场景 1 · 空 BP（版本强度主导）", {"banned": [], "ally": [], "enemy": []}, d, by_id)
    scenario("场景 2 · 己方缺对抗路/游走，敌方偏回复", {
        "banned": ["dayu", "shaosiyuan", "jing", "machao"],
        "ally": ["yunying", "zhenji", "direnjie"],
        "enemy": ["baiqi", "haiyue", "dunshan"],
        "masteries": ["dayu"],
    }, d, by_id)
    scenario("场景 3 · 指定游走，敌方高回复高突进", {
        "banned": ["dayu", "shaosiyuan", "dunshan"],
        "ally": ["machao", "shenmengxi", "aoyin"],
        "enemy": ["minyue", "chengyaojin", "jing", "houyi"],
        "focusLane": "游走",
    }, d, by_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
