#!/usr/bin/env python3
"""DraftTracker 的 Python 参考实现（与 app/HonorDraft/DraftTracker.swift 逐条对齐）。

连续视频增强：把逐帧 BP 识别结果按区域累计为英雄证据分，跨帧投票确认，
确认后在个别帧漏检时保持不丢；持续选人阶段逐个追加，直到整局结束或检测到新开一局。

仅用于离线验证算法与生成测试报告；App 内为 Swift 原生实现，不依赖本文件。
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class TrackerConfig:
    min_hits: int = 2
    confirm_score: float = 1.0
    min_mean_confidence: float = 0.56
    miss_decay: float = 0.72
    confirmed_miss_decay: float = 0.985
    hit_decay: float = 0.985
    release_score: float = 0.30
    max_score: float = 3.0
    banned_capacity: int = 10
    side_capacity: int = 5
    new_round_frames: int = 6
    new_round_min_observations: int = 3
    new_round_max_overlap_ratio: float = 0.5
    # 同区域同槽位冲突：两个不同英雄的确认位置落在同一头像槽（|dx|、|dy| 均小于阈值）时只保留证据高的
    slot_dedupe_dx: float = 0.045
    slot_dedupe_dy: float = 0.045


ZONES = ("banned", "ally", "enemy")


def weight_for(conf: float) -> float:
    return min(1.4, max(0.35, (conf - 0.50) / 0.25))


@dataclass
class Entry:
    zone: str
    hero_id: str
    name: str
    score: float
    hits: int
    conf_sum: float
    best_confidence: float
    last_frame: int
    confirmed: bool = False
    x: float = 0.0
    y: float = 0.0

    @property
    def mean_confidence(self) -> float:
        return self.conf_sum / self.hits if self.hits else 0.0


@dataclass
class ScanResult:
    """与 App 的 ScanResult 对应；items[zone] = {hero_id: ScanObservation} 列表。"""
    banned: list = field(default_factory=list)
    ally: list = field(default_factory=list)
    enemy: list = field(default_factory=list)
    frame_signature: str = ""

    @property
    def is_empty(self) -> bool:
        return not (self.banned or self.ally or self.enemy)


@dataclass
class Observation:
    hero_id: str
    name: str
    confidence: float
    x: float = 0.0
    y: float = 0.0

    @property
    def id(self) -> str:
        return self.hero_id


class DraftTracker:
    def __init__(self, config: TrackerConfig | None = None):
        self.cfg = config or TrackerConfig()
        self.entries: dict[str, dict[str, Entry]] = {z: {} for z in ZONES}
        self.frame_count = 0
        self.ban_seen_frames = 0
        self.snapshot = ScanResult()

    # ---- 对外接口（对应 Swift 的 reset / ingest / currentSnapshot） ----
    def reset(self) -> None:
        self.entries = {z: {} for z in ZONES}
        self.snapshot = ScanResult()
        self.frame_count = 0
        self.ban_seen_frames = 0

    def ingest(self, frame: ScanResult) -> ScanResult:
        cfg = self.cfg
        self.frame_count += 1
        observed = self._group(frame)

        confirmed_banned = {e.hero_id for e in self.entries["banned"].values() if e.confirmed}
        obs_banned = set(observed["banned"].keys())
        if len(obs_banned) >= cfg.new_round_min_observations:
            self.ban_seen_frames += 1
        elif obs_banned or not frame.banned:
            self.ban_seen_frames = 0
        if len(confirmed_banned) >= cfg.new_round_min_observations and self.ban_seen_frames >= cfg.new_round_frames:
            overlap = len(obs_banned & confirmed_banned) / max(1, len(obs_banned))
            if overlap < cfg.new_round_max_overlap_ratio:
                self.reset()
                self.frame_count = 1
        elif self.ban_seen_frames >= cfg.new_round_frames:
            self.ban_seen_frames = 0

        for zone in ZONES:
            obs = observed[zone]
            table = self.entries[zone]
            for hero_id, e in list(table.items()):
                if hero_id in obs:
                    o = obs[hero_id]
                    e.score = min(cfg.max_score, e.score * cfg.hit_decay + weight_for(o[0]))
                    e.hits += 1
                    e.conf_sum += o[0]
                    e.best_confidence = max(e.best_confidence, o[0])
                    e.last_frame = self.frame_count
                    e.name = o[1]
                    e.x, e.y = o[2], o[3]
                else:
                    e.score *= cfg.confirmed_miss_decay if e.confirmed else cfg.miss_decay
                    if e.confirmed and e.score < cfg.release_score:
                        del table[hero_id]
                    elif not e.confirmed and e.score < cfg.release_score * 0.6:
                        del table[hero_id]
            for hero_id, (conf, name, x, y) in obs.items():
                if hero_id in table:
                    continue
                e = Entry(zone=zone, hero_id=hero_id, name=name, score=weight_for(conf),
                          hits=1, conf_sum=conf, best_confidence=conf,
                          last_frame=self.frame_count, confirmed=cfg.min_hits <= 1, x=x, y=y)
                table[hero_id] = e
            for e in table.values():
                if e.confirmed:
                    continue
                if (e.hits >= cfg.min_hits and e.score >= cfg.confirm_score
                        and e.mean_confidence >= cfg.min_mean_confidence):
                    e.confirmed = True

        self.snapshot = self._build_snapshot()
        return self.snapshot

    # ---- 内部逻辑 ----
    @staticmethod
    def _group(frame: ScanResult) -> dict[str, dict[str, tuple]]:
        out: dict[str, dict[str, tuple]] = {z: {} for z in ZONES}
        for zone in ZONES:
            table = out[zone]
            for item in getattr(frame, zone):
                prev = table.get(item.hero_id)
                if prev is None or item.confidence > prev[0]:
                    table[item.hero_id] = (item.confidence, item.name, item.x, item.y)
        return out

    def _build_snapshot(self) -> ScanResult:
        cfg = self.cfg
        all_confirmed = [e for z in ZONES for e in self.entries[z].values() if e.confirmed]
        all_confirmed.sort(key=lambda e: (-e.score, -e.last_frame, e.hero_id))
        used: set[str] = set()
        picked: dict[str, list[Entry]] = {z: [] for z in ZONES}
        for e in all_confirmed:
            if e.hero_id in used:
                continue
            cap = cfg.banned_capacity if e.zone == "banned" else cfg.side_capacity
            if len(picked[e.zone]) >= cap:
                continue
            # 同一槽位出现两个不同英雄（例如模糊帧把刘备认成蚩奼），只保留证据分更高的那个
            if any(abs(e.x - p.x) <= cfg.slot_dedupe_dx and abs(e.y - p.y) <= cfg.slot_dedupe_dy
                   for p in picked[e.zone]):
                continue
            used.add(e.hero_id)
            picked[e.zone].append(e)

        def to_obs(e: Entry) -> Observation:
            return Observation(e.hero_id, e.name, e.best_confidence, e.x, e.y)

        res = ScanResult(
            banned=[to_obs(e) for e in picked["banned"]],
            ally=[to_obs(e) for e in picked["ally"]],
            enemy=[to_obs(e) for e in picked["enemy"]],
        )
        for zone in ZONES:
            getattr(res, zone).sort(key=lambda o: (o.y, o.x))
        b = ",".join(o.hero_id for o in res.banned)
        a = ",".join(o.hero_id for o in res.ally)
        e = ",".join(o.hero_id for o in res.enemy)
        res.frame_signature = f"B:{b}|A:{a}|E:{e}"
        return res


# ---------------- 测评辅助 ----------------

def names(result: ScanResult, zone: str) -> set[str]:
    return {o.name for o in getattr(result, zone)}


def score_against(gt: dict[str, set[str]], result: ScanResult) -> dict:
    """按区域计算 micro precision / recall / F1（英雄名集合）。"""
    tp = fp = fn = 0
    for zone in ZONES:
        pred = {o.name for o in getattr(result, zone)}
        truth = gt.get(zone, set())
        tp += len(pred & truth)
        fp += len(pred - truth)
        fn += len(truth - pred)
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall, "f1": f1}
