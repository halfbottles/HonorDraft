import Foundation

/// 连续视频增强判断：把逐帧识别结果按区域累计为「英雄证据分」，跨帧投票确认，
/// 确认后的英雄在个别帧漏检时保持不丢，直到整局 BP 结束或检测到新开一局。
///
/// 背景：真实 BP 从禁用阶段结束后逐个选人，整个过程持续 30–60 秒；摄像头单帧
/// 可能因为手抖、反光、失焦漏掉某个头像，或把头像误配成别的英雄。逐帧直接覆盖
/// 结果会把已经选好的英雄冲掉。本类改为：
/// 1. 每个区域（禁用 / 己方 / 敌方）对每位英雄累加置信度权重；
/// 2. 至少跨 2 帧出现、证据分达阈值、平均置信度达标才「确认」；
/// 3. 已确认项采用慢衰减（约 100 帧才释放），选人阶段逐帧漏检不会丢失；
/// 4. 同一英雄不会同时出现在两个区域；每区有容量上限（禁用 10、双方各 5）；
/// 5. 同区域同一槽位出现两个不同英雄（模糊帧把刘备认成蚩奼）时，只保留证据分更高的那个；
/// 6. 连续多帧出现与已确认禁用完全不同的禁用画面时，判定为新开一局并清零。
///
/// 纯本地计算：只处理识别结果，不读取游戏内存、不发送任何控制指令。
final class DraftTracker {

    struct Config {
        /// 至少跨多少帧命中才可确认
        var minHits: Int = 2
        /// 确认所需证据分（置信度 0.75 约两帧达标，0.60 约三帧达标）
        var confirmScore: Double = 1.0
        /// 已确认前的平均置信度下限
        var minMeanConfidence: Double = 0.56
        /// 未确认候选漏检时的证据衰减
        var missDecay: Double = 0.72
        /// 已确认项漏检时的慢衰减（保证选人阶段不丢禁用 / 已选）
        var confirmedMissDecay: Double = 0.985
        /// 命中帧对历史证据的轻微衰减（让持续的新观测能慢慢改写旧结论）
        var hitDecay: Double = 0.985
        /// 已确认项证据低于该值才释放
        var releaseScore: Double = 0.30
        /// 单英雄证据分上限
        var maxScore: Double = 3.0
        /// 密码区容量
        var bannedCapacity: Int = 10
        var sideCapacity: Int = 5
        /// 新开一局判定：连续多少帧出现「禁用区 ≥3 个头像」且与已确认禁用重叠率低于阈值
        var newRoundFrames: Int = 6
        var newRoundMinObservations: Int = 3
        var newRoundMaxOverlapRatio: Double = 0.5
        /// 同区域同槽位冲突：两个不同英雄的确认位置落在同一头像槽（|dx|、|dy| 均小于阈值，归一化坐标）
        /// 时只保留证据分更高的那个（例如模糊帧把刘备认成蚩奼，两个都累计够票时只留一个）
        var slotDedupeDx: Double = 0.045
        var slotDedupeDy: Double = 0.045
    }

    enum Zone: String, CaseIterable {
        case banned, ally, enemy

        var capacityKey: String { rawValue }
    }

    struct Entry {
        let zone: Zone
        let heroId: String
        var name: String
        var score: Double
        var hits: Int
        var confSum: Double
        var bestConfidence: Double
        var lastFrame: Int
        var confirmed: Bool
        var x: Double
        var y: Double

        var meanConfidence: Double { hits > 0 ? confSum / Double(hits) : 0 }
    }

    /// 每帧回传给界面的进度快照
    struct Progress {
        let frameCount: Int
        let rawBanned: Int
        let rawAlly: Int
        let rawEnemy: Int
        let stableBanned: Int
        let stableAlly: Int
        let stableEnemy: Int
        let stage: String
    }

    private struct Obs {
        var name: String
        var conf: Double
        var x: Double
        var y: Double
    }

    let config: Config
    private let lock = NSLock()
    private var entries: [Zone: [String: Entry]] = [:]
    private var snapshot = ScanResult()
    private var frameCount = 0
    private var banSeenFrames = 0

    init(config: Config = Config()) {
        self.config = config
    }

    // MARK: - 对外接口

    /// 清空累计（手动重置 / 暂停后重新开始 / 新开一局）
    func reset() {
        lock.lock()
        defer { lock.unlock() }
        resetLocked()
    }

    func currentSnapshot() -> ScanResult {
        lock.lock()
        defer { lock.unlock() }
        return snapshot
    }

    /// 摄入一帧原始识别结果，返回跨帧投票后的稳定结果。
    @discardableResult
    func ingest(_ frame: ScanResult) -> ScanResult {
        lock.lock()
        defer { lock.unlock() }
        return ingestLocked(frame)
    }

    /// 给界面展示的进度（不修改状态）
    func progress(for raw: ScanResult) -> Progress {
        lock.lock()
        defer { lock.unlock() }
        let stable = snapshot
        let side = stable.ally.count + stable.enemy.count
        let stage: String
        if stable.banned.isEmpty && side == 0 {
            stage = frameCount == 0 ? "等待第 1 帧识别" : "连续识别中（第 \(frameCount) 帧，尚未确认）"
        } else if side == 0 {
            stage = "禁用阶段 · 连续累计第 \(frameCount) 帧"
        } else {
            stage = "选人阶段 · 持续跟踪第 \(frameCount) 帧"
        }
        return Progress(
            frameCount: frameCount,
            rawBanned: raw.banned.count, rawAlly: raw.ally.count, rawEnemy: raw.enemy.count,
            stableBanned: stable.banned.count, stableAlly: stable.ally.count, stableEnemy: stable.enemy.count,
            stage: stage
        )
    }

    // MARK: - 核心累计逻辑

    private func ingestLocked(_ frame: ScanResult) -> ScanResult {
        frameCount += 1
        let observed = groupObservations(frame)

        // 1) 新开一局判定：只在「禁用区画面重新出现且和已确认禁用几乎不重叠」时触发，
        //    避免选人阶段画面切换到英雄池网格时误清空。
        let confirmedBanned = Set((entries[.banned] ?? [:]).values.filter { $0.confirmed }.map { $0.heroId })
        let obsBanned = Set(observed[.banned]?.keys.map { $0 } ?? [])
        if obsBanned.count >= config.newRoundMinObservations {
            banSeenFrames += 1
        } else if !obsBanned.isEmpty || frame.banned.isEmpty {
            banSeenFrames = 0
        }
        if confirmedBanned.count >= config.newRoundMinObservations && banSeenFrames >= config.newRoundFrames {
            let overlap = Double(obsBanned.intersection(confirmedBanned).count) / Double(max(1, obsBanned.count))
            if overlap < config.newRoundMaxOverlapRatio {
                resetLocked()
                frameCount = 1  // 本帧作为新一局第 1 帧继续累计
            }
        } else if banSeenFrames >= config.newRoundFrames {
            // 连续出现禁用画面但内容与已确认一致 → 不是新局，清零计数避免累积
            banSeenFrames = 0
        }

        // 2) 证据累计
        for zone in Zone.allCases {
            let obs = observed[zone] ?? [:]
            var table = entries[zone] ?? [:]

            for (heroId, var e) in table {
                if let o = obs[heroId] {
                    e.score = min(config.maxScore, e.score * config.hitDecay + weight(for: o.conf))
                    e.hits += 1
                    e.confSum += o.conf
                    e.bestConfidence = max(e.bestConfidence, o.conf)
                    e.lastFrame = frameCount
                    e.name = o.name
                    e.x = o.x
                    e.y = o.y
                    table[heroId] = e
                } else {
                    e.score *= e.confirmed ? config.confirmedMissDecay : config.missDecay
                    if e.confirmed && e.score < config.releaseScore {
                        table.removeValue(forKey: heroId)
                    } else if !e.confirmed && e.score < config.releaseScore * 0.6 {
                        table.removeValue(forKey: heroId)
                    } else {
                        table[heroId] = e
                    }
                }
            }

            for (heroId, o) in obs where table[heroId] == nil {
                var e = Entry(
                    zone: zone, heroId: heroId, name: o.name,
                    score: weight(for: o.conf), hits: 1, confSum: o.conf,
                    bestConfidence: o.conf, lastFrame: frameCount,
                    confirmed: false, x: o.x, y: o.y
                )
                if config.minHits <= 1 { e.confirmed = true }
                table[heroId] = e
            }

            for (heroId, var e) in table where !e.confirmed {
                if e.hits >= config.minHits,
                   e.score >= config.confirmScore,
                   e.meanConfidence >= config.minMeanConfidence {
                    e.confirmed = true
                    table[heroId] = e
                }
            }
            entries[zone] = table
        }

        snapshot = buildSnapshot()
        return snapshot
    }

    /// 把单帧结果按区域去重成 [Zone: [heroId: Obs]]（同区同英雄取最高置信度）
    private func groupObservations(_ frame: ScanResult) -> [Zone: [String: Obs]] {
        var out: [Zone: [String: Obs]] = [:]
        func add(_ zone: Zone, _ items: [ScanObservation]) {
            var table = out[zone] ?? [:]
            for item in items {
                if var existing = table[item.heroId] {
                    if item.confidence > existing.conf {
                        existing.conf = item.confidence
                        existing.x = item.x
                        existing.y = item.y
                        table[item.heroId] = existing
                    }
                } else {
                    table[item.heroId] = Obs(name: item.name, conf: item.confidence, x: item.x, y: item.y)
                }
            }
            out[zone] = table
        }
        add(.banned, frame.banned)
        add(.ally, frame.ally)
        add(.enemy, frame.enemy)
        return out
    }

    /// 置信度 → 投票权重：0.55→0.35，0.60→0.40，0.75→1.0，0.90→1.4（上限 1.4）
    private func weight(for confidence: Double) -> Double {
        return min(1.4, max(0.35, (confidence - 0.50) / 0.25))
    }

    /// 汇总已确认项：跨区域去重（同一英雄只保留证据最高的一次）+ 按区域容量截断
    private func buildSnapshot() -> ScanResult {
        var all: [Entry] = []
        for zone in Zone.allCases {
            for e in (entries[zone] ?? [:]).values where e.confirmed {
                all.append(e)
            }
        }
        all.sort { a, b in
            if a.score != b.score { return a.score > b.score }
            if a.lastFrame != b.lastFrame { return a.lastFrame > b.lastFrame }
            return a.heroId < b.heroId
        }

        var used = Set<String>()
        var picked: [Zone: [Entry]] = [.banned: [], .ally: [], .enemy: []]
        for e in all {
            guard !used.contains(e.heroId) else { continue }
            let cap = e.zone == .banned ? config.bannedCapacity : config.sideCapacity
            guard (picked[e.zone]?.count ?? 0) < cap else { continue }
            // 同一槽位两个不同英雄（模糊帧易混：刘备/蚩奼、庄周/少司缘）：只保留证据分更高的那个
            let conflict = (picked[e.zone] ?? []).contains { p in
                abs(e.x - p.x) <= config.slotDedupeDx && abs(e.y - p.y) <= config.slotDedupeDy
            }
            if conflict { continue }
            used.insert(e.heroId)
            picked[e.zone, default: []].append(e)
        }

        var result = ScanResult()
        func toObs(_ e: Entry) -> ScanObservation {
            ScanObservation(
                id: "\(e.zone.rawValue):\(e.heroId)", heroId: e.heroId, name: e.name,
                confidence: e.bestConfidence, x: e.x, y: e.y
            )
        }
        result.banned = (picked[.banned] ?? []).map(toObs)
        result.ally = (picked[.ally] ?? []).map(toObs)
        result.enemy = (picked[.enemy] ?? []).map(toObs)
        result.banned.sort { $0.y == $1.y ? $0.x < $1.x : $0.y < $1.y }
        result.ally.sort { $0.y == $1.y ? $0.x < $1.x : $0.y < $1.y }
        result.enemy.sort { $0.y == $1.y ? $0.x < $1.x : $0.y < $1.y }

        let b = result.banned.map { $0.heroId }.joined(separator: ",")
        let a = result.ally.map { $0.heroId }.joined(separator: ",")
        let en = result.enemy.map { $0.heroId }.joined(separator: ",")
        result.frameSignature = "B:\(b)|A:\(a)|E:\(en)"
        return result
    }

    private func resetLocked() {
        entries.removeAll()
        snapshot = ScanResult()
        frameCount = 0
        banSeenFrames = 0
    }
}
