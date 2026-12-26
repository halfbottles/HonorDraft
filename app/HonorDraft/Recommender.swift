import Foundation

/// 可解释的加权评分引擎（满分 100）
/// 准入分：目标分路 32 + 熟练池 6；局势分：版本强度 24 + 阵容协同 22 + 对位克制 16
/// 候选集 = 适配目标分路 ∩ 用户标记熟练，剔除 Ban 与双方已选
enum Recommender {

    private static let keyTags = [
        "frontline", "hardControl", "aoeControl", "protect", "magicDamage",
        "physicalDamage", "vision", "engage", "heal"
    ]

    static func rank(in catalog: HeroCatalog, draft: DraftState, limit: Int = 8) -> [ScoreBreakdown] {
        let excluded = draft.allPickedOrBanned
        let allySet = Set(draft.allyPicks)
        let allyTags = Set(draft.allyPicks.flatMap { catalog.byId[$0]?.tags ?? [] })
        let enemyTags = Set(draft.enemyPicks.flatMap { catalog.byId[$0]?.tags ?? [] })

        /// 目标分路（focusLane）是唯一的分析视角：
        /// 选定后只保留能打该分路的英雄，且对位克制只统计该分路的敌方英雄。
        /// 熟练池（masteries）是第二道准入：玩家只从自己会玩的英雄里选备选。
        let targetLane = draft.focusLane
        let masteries = draft.masteries
        let laneOpponents = targetLane.isEmpty ? [] : draft.enemyPicks.filter {
            (catalog.byId[$0]?.lanes ?? []).contains(targetLane)
        }

        var results: [ScoreBreakdown] = []

        for hero in catalog.heroes {
            if excluded.contains(hero.id) { continue }
            let candidateLanes = Set(hero.lanes)
            if !targetLane.isEmpty && !candidateLanes.contains(targetLane) { continue }
            if !masteries.contains(hero.id) { continue }

            var reasons: [String] = []

            // 1. 目标分路适配（0-32，准入分：能打目标分路即得满，其余不参与推荐）
            let laneScore: Double = 32
            if !targetLane.isEmpty {
                reasons.append("适配目标\(targetLane)")
            }

            // 2. 版本强度（0-24）
            let tierScore: Double = hero.tier == 0 ? 16 : (hero.tier == 1 ? 11 : 6)
            let winScore = max(0, min(8, (hero.winRate - 50) / 5 * 8))
            let powerScore = tierScore + winScore
            reasons.append("T\(hero.tier) · 胜率 \(String(format: "%.1f", hero.winRate))%")

            // 3. 阵容协同（0-22）
            let explicit = hero.synergies.filter { allySet.contains($0) }
            var synergyScore = min(10, Double(explicit.count) * 5)
            for name in explicit.prefix(2) {
                reasons.append("配合\(catalog.name(of: name))")
            }
            let missingTags = Set(keyTags).subtracting(allyTags)
            let fillTags = hero.tags.filter { missingTags.contains($0) }
            synergyScore += min(12, Double(fillTags.count) * 3)
            for tag in fillTags.prefix(2) {
                reasons.append("补足\(catalog.tagLabel(tag))")
            }

            // 4. 对位克制（0-16）：只针对目标分路上的敌方英雄
            var counterScore = 0.0
            let direct = laneOpponents.filter { hero.counters.contains($0) }
            counterScore += min(10, Double(direct.count) * 5)
            for enemyId in direct.prefix(2) {
                reasons.append("对位克制\(catalog.name(of: enemyId))")
            }
            if enemyTags.contains("heal") && hero.tags.contains("antiHeal") {
                counterScore += 3
                reasons.append("反制敌方回复")
            }
            if enemyTags.contains("dive") && hero.tags.contains("antiDive") {
                counterScore += 3
                reasons.append("反制敌方突进")
            }
            counterScore = min(16, counterScore)

            // 5. 熟练池准入（0-6）：所有入选候选均为熟练英雄，得固定准入分
            let masteryScore: Double = 6

            let total = laneScore + powerScore + synergyScore + counterScore + masteryScore
            results.append(ScoreBreakdown(
                hero: hero,
                laneScore: laneScore,
                powerScore: powerScore,
                synergyScore: synergyScore,
                counterScore: counterScore,
                masteryScore: masteryScore,
                total: total,
                reasons: reasons
            ))
        }

        return results.sorted {
            if abs($0.total - $1.total) > 0.01 { return $0.total > $1.total }
            return $0.hero.winRate > $1.hero.winRate
        }.prefix(limit).map { $0 }
    }

    static func diagnosis(in catalog: HeroCatalog, draft: DraftState) -> (missing: [String], threats: [String]) {
        let allyTags = Set(draft.allyPicks.flatMap { catalog.byId[$0]?.tags ?? [] })
        let enemyTags = Set(draft.enemyPicks.flatMap { catalog.byId[$0]?.tags ?? [] })
        let missing = keyTags.filter { !allyTags.contains($0) }
        let threatTags = ["heal", "dive", "aoeControl", "trueDamage", "antiStealth", "splitPush"]
        let threats = threatTags.filter { enemyTags.contains($0) }
        return (missing, threats)
    }
}
