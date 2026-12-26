#!/usr/bin/env python3
"""连续视频增强（DraftTracker）的参考实现离线测试。

覆盖：
  T1 禁用阶段逐个出现：单帧漏检 + 误检场景下，跨帧投票是否收敛到完整真值
  T2 选人阶段逐个选人：禁用保留，双方已选逐个追加，不提前泄漏未出现英雄
  T3 整段画面丢失（切到英雄池/反光/失焦）：已确认结果保持不丢
  T4 新开一局：禁用画面与旧局几乎不重叠 → 自动清零重来
  T5 低置信度需更多帧才确认；同英雄不会同时出现在两个区域
  T6 同槽位冲突：两个英雄落在同一头像槽时只保留证据分高的那个，不同槽位互不影响

Swift 端 app/HonorDraft/DraftTracker.swift 与 tools/draft_tracker.py 共用同一套常数与流程。
"""
from __future__ import annotations

import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from draft_tracker import DraftTracker, Observation, ScanResult, names, score_against  # noqa: E402

ALL_HEROES = [
    "庄周", "刘邦", "敖隐", "墨子", "朵莉亚", "嫦娥", "明世隐", "盾山", "东皇太一", "澜",
    "大司命", "诸葛亮", "阿轲", "马超", "夏洛特", "元歌", "李白", "韩信", "吕布", "貂蝉",
    "蔡文姬", "瑶", "大乔", "孙尚香", "鲁班七号", "张飞", "牛魔", "白起", "廉颇", "钟馗",
]


def make_frame(zone_names: dict[str, set[str]], rng: random.Random,
               detect_prob: float = 0.82, misread_prob: float = 0.06,
               conf_range: tuple[float, float] = (0.58, 0.92)) -> ScanResult:
    """按区域生成一帧带漏检/误检的原始识别结果。"""
    frame = ScanResult()
    for zone, truth in zone_names.items():
        items = []
        for i, name in enumerate(sorted(truth)):
            if rng.random() > detect_prob:
                continue
            conf = rng.uniform(*conf_range)
            items.append(Observation(name, name, conf, 0.3 + 0.05 * i, 0.4))
        # 单帧误检：区域里凭空多出一个不在真值中的英雄
        if rng.random() < misread_prob:
            wrong = rng.choice([h for h in ALL_HEROES if h not in truth])
            items.append(Observation(wrong, wrong, rng.uniform(0.56, 0.68), 0.5, 0.5))
        setattr(frame, zone, items)
    return frame


def f1_of(gt: dict[str, set[str]], result: ScanResult) -> float:
    return score_against(gt, result)["f1"]


# ---------------------------------------------------------------- T1
def test_ban_fill(rng: random.Random) -> dict:
    tracker = DraftTracker()
    order = ["庄周", "刘邦", "敖隐", "墨子", "朵莉亚", "嫦娥", "明世隐", "盾山", "东皇太一", "澜"]
    revealed: set[str] = set()
    raw_f1s, trk_f1s, reveal_at_confirm = [], [], {}
    for frame_idx in range(1, 25):
        # 第 1-5 帧每帧新亮出 2 个禁用位，中间穿插若干保持帧
        if frame_idx <= 5:
            revealed |= set(order[(frame_idx - 1) * 2: frame_idx * 2])
        gt = {"banned": set(revealed), "ally": set(), "enemy": set()}
        raw = make_frame(gt, rng, detect_prob=0.80, misread_prob=0.10)
        raw_f1s.append(f1_of(gt, raw))
        stable = tracker.ingest(raw)
        trk_f1s.append(f1_of(gt, stable))
        for o in stable.banned:
            reveal_at_confirm.setdefault(o.name, frame_idx)
    gt = {"banned": set(order), "ally": set(), "enemy": set()}
    final = score_against(gt, tracker.snapshot)
    # 每个英雄平均在出现后多少帧被确认
    lag = sum(reveal_at_confirm[n] - (order.index(n) // 2 + 1) for n in order) / len(order)
    return {
        "final": final, "raw_f1_avg": sum(raw_f1s) / len(raw_f1s),
        "tracker_f1_avg": sum(trk_f1s) / len(trk_f1s), "avg_confirm_lag_frames": lag,
        "raw_last_f1": raw_f1s[-1], "tracker_last_f1": trk_f1s[-1],
        "pass": final["tp"] == 10 and final["fp"] == 0,
    }


# ---------------------------------------------------------------- T2
def test_pick_accumulation(rng: random.Random) -> dict:
    tracker = DraftTracker()
    bans = ["庄周", "刘邦", "敖隐", "墨子", "朵莉亚", "嫦娥", "明世隐", "盾山", "东皇太一", "澜"]
    ally_seq = ["马超", "李白", "韩信", "吕布", "蔡文姬"]
    enemy_seq = ["貂蝉", "瑶", "大乔", "孙尚香", "张飞"]
    # 禁用阶段先稳定 12 帧
    for _ in range(12):
        tracker.ingest(make_frame({"banned": set(bans), "ally": set(), "enemy": set()}, rng, 0.85, 0.05))

    reveal_at: dict[str, int] = {}
    leaks = 0
    confirm_lag: list[int] = []
    confirmed_once: set[str] = set()
    for i in range(36):
        # 每 3 帧亮出一个选择：k=0 己方1、k=1 敌方1、k=2 己方2……直到 10 个选完
        k = i // 3
        if i % 3 == 0 and k < 10:
            if k % 2 == 0:
                name = ally_seq[k // 2]
            else:
                name = enemy_seq[k // 2]
            reveal_at[name] = i
        revealed_ally = [n for n in ally_seq if n in reveal_at]
        revealed_enemy = [n for n in enemy_seq if n in reveal_at]
        raw = make_frame({
            "banned": set(bans), "ally": set(revealed_ally), "enemy": set(revealed_enemy),
        }, rng, detect_prob=0.72, misread_prob=0.07)
        stable = tracker.ingest(raw)
        # 不得提前泄漏尚未亮出的选择
        if not set(o.name for o in stable.ally) <= set(revealed_ally):
            leaks += 1
        if not set(o.name for o in stable.enemy) <= set(revealed_enemy):
            leaks += 1
        for o in stable.ally + stable.enemy:
            if o.name in reveal_at and o.name not in confirmed_once:
                confirmed_once.add(o.name)
                confirm_lag.append(i - reveal_at[o.name])

    gt = {"banned": set(bans), "ally": set(ally_seq), "enemy": set(enemy_seq)}
    final = score_against(gt, tracker.snapshot)
    return {
        "final": final, "leaks": leaks,
        "avg_pick_confirm_lag_frames": sum(confirm_lag) / len(confirm_lag) if confirm_lag else -1,
        "pass": final["fp"] == 0 and final["fn"] == 0 and leaks == 0,
    }


# ---------------------------------------------------------------- T3
def test_blackout_keeps_result(rng: random.Random) -> dict:
    tracker = DraftTracker()
    gt = {"banned": {"庄周", "刘邦", "敖隐", "墨子"}, "ally": {"马超", "李白"}, "enemy": {"貂蝉"}}
    for _ in range(8):
        tracker.ingest(make_frame(gt, rng, detect_prob=0.95, misread_prob=0.0))
    before = tracker.snapshot.frame_signature
    for _ in range(20):
        tracker.ingest(ScanResult())  # 摄像头丢失 / 画面切到英雄池
    after = tracker.snapshot.frame_signature
    return {"before": before, "after": after, "pass": before == after and before != ""}


# ---------------------------------------------------------------- T4
def test_new_round_reset(rng: random.Random) -> dict:
    tracker = DraftTracker()
    old = {"banned": {"庄周", "刘邦", "敖隐", "墨子", "朵莉亚"},
           "ally": {"马超", "李白"}, "enemy": {"貂蝉"}}
    for _ in range(10):
        tracker.ingest(make_frame(old, rng, detect_prob=0.9, misread_prob=0.0))
    new_bans = {"东皇太一", "澜", "大司命", "诸葛亮", "阿轲"}
    new_gt = {"banned": new_bans, "ally": {"韩信"}, "enemy": {"瑶"}}
    reset_frame = None
    for i in range(16):
        frame = make_frame(new_gt if i >= 6 else {"banned": new_bans, "ally": set(), "enemy": set()},
                           rng, detect_prob=0.9, misread_prob=0.0)
        stable = tracker.ingest(frame)
        if reset_frame is None and not (set(o.name for o in stable.banned) & set(old["banned"])):
            reset_frame = i
    final = score_against(new_gt, tracker.snapshot)
    stale = names(tracker.snapshot, "ally") & old["ally"] | names(tracker.snapshot, "enemy") & old["enemy"]
    return {"final": final, "reset_frame": reset_frame, "stale_from_old_round": sorted(stale),
            "pass": final["fp"] == 0 and final["fn"] == 0 and not stale}


# ---------------------------------------------------------------- T5
def test_confidence_and_dedupe(rng: random.Random) -> dict:
    tracker = DraftTracker()
    # 5a 低置信度 0.56：2 帧不确认、3 帧确认
    frame = ScanResult(banned=[Observation("庄周", "庄周", 0.56)])
    tracker.ingest(frame)
    after1 = len(tracker.snapshot.banned)
    tracker.ingest(frame)
    after2 = len(tracker.snapshot.banned)
    tracker.ingest(frame)
    after3 = len(tracker.snapshot.banned)
    # 5b 同英雄同时出现在禁用与己方：只能保留证据更高的一个区域
    tr2 = DraftTracker()
    for _ in range(4):
        tr2.ingest(ScanResult(
            banned=[Observation("刘邦", "刘邦", 0.90)],
            ally=[Observation("刘邦", "刘邦", 0.60)],
        ))
    in_banned = names(tr2.snapshot, "banned")
    in_ally = names(tr2.snapshot, "ally")
    ok = after1 == 0 and after2 == 0 and after3 == 1 and in_banned == {"刘邦"} and in_ally == set()
    return {"after_1_2_3_frames": [after1, after2, after3],
            "banned": sorted(in_banned), "ally": sorted(in_ally), "pass": ok}


# ---------------------------------------------------------------- T6
def test_slot_conflict(rng: random.Random) -> dict:
    """同一槽位出现两个不同英雄（模糊帧把刘备认成蚩奼）：只保留证据分更高的那个；不同槽位不受影响。"""
    tr = DraftTracker()
    for _ in range(4):
        tr.ingest(ScanResult(banned=[
            Observation("刘备", "刘备", 0.66, 0.52, 0.36),
            Observation("蚩奼", "蚩奼", 0.60, 0.525, 0.362),
            Observation("庄周", "庄周", 0.80, 0.30, 0.36),
        ]))
    kept = sorted(names(tr.snapshot, "banned"))
    # 只有蚩奼证据更强时才应改留蚩奼
    tr2 = DraftTracker()
    for _ in range(4):
        tr2.ingest(ScanResult(banned=[
            Observation("刘备", "刘备", 0.58, 0.52, 0.36),
            Observation("蚩奼", "蚩奼", 0.72, 0.52, 0.36),
        ]))
    kept2 = sorted(names(tr2.snapshot, "banned"))
    ok = kept == sorted(["庄周", "刘备"]) and kept2 == ["蚩奼"]
    return {"kept": kept, "kept_when_chicha_stronger": kept2, "pass": ok}


def main() -> int:
    rng = random.Random(20261226)
    results = {
        "T1_ban_fill": test_ban_fill(rng),
        "T2_pick_accumulation": test_pick_accumulation(rng),
        "T3_blackout_keeps_result": test_blackout_keeps_result(rng),
        "T4_new_round_reset": test_new_round_reset(rng),
        "T5_confidence_and_dedupe": test_confidence_and_dedupe(rng),
        "T6_slot_conflict": test_slot_conflict(rng),
    }
    all_pass = True
    for name, r in results.items():
        print(f"=== {name} ===  {'PASS' if r['pass'] else 'FAIL'}")
        for k, v in r.items():
            if k == "pass":
                continue
            if isinstance(v, float):
                print(f"  {k}: {v:.3f}")
            elif isinstance(v, dict) and "f1" in v:
                print(f"  {k}: tp={v['tp']} fp={v['fp']} fn={v['fn']} "
                      f"P={v['precision']:.3f} R={v['recall']:.3f} F1={v['f1']:.3f}")
            else:
                print(f"  {k}: {v}")
        all_pass = all_pass and r["pass"]
    print("\nRESULT:", "ALL PASS" if all_pass else "SOME FAILED")
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
