import Foundation

/// 可解释的加权评分引擎（满分 100）
/// 分路缺口 32 + 版本强度 24 + 阵容协同 22 + 对位克制 16 + 熟练度 6
enum Recommender {

    private static let keyTags = [
        "frontline", "hardControl", "aoeControl", "protect", "magicDamage",
        "physicalDamage", "vision", "engage", "heal"
    ]

    static func rank(in catalog: HeroCatalog, draft: DraftState, limit: Int = 8) -> [ScoreBreakdown] {
        let excluded = draft.allPickedOrBanned
        let allySet = Set(draft.allyPicks)
        let allyLanes = Set(draft.allyPicks.flatMap { catalog.byId[$0]?.lanes ?? [] })
        let allyTags = Set(draft.allyPicks.flatMap { catalog.byId[$0]?.tags ?? [] })
        let enemyTags = Set(draft.enemyPicks.flatMap { catalog.byId[$0]?.tags ?? [] })

        var results: [ScoreBreakdown] = []

        for hero in catalog.heroes {
            if excluded.contains(hero.id) { continue }

            var reasons: [String] = []

            // 1. 分路缺口（0-32）
            let laneScore: Double
            let candidateLanes = Set(hero.lanes)
            if !draft.focusLane.isEmpty {
                if candidateLanes.contains(draft.focusLane) {
                    laneScore = allyLanes.contains(draft.focusLane) ? 20 : 32
                    reasons.append(allyLanes.contains(draft.focusLane) ? "可摇摆至目标分路" : "命中你指定的\(draft.focusLane)")
                } else {
                    laneScore = candidateLanes.subtracting(allyLanes).isEmpty ? 0 : 8
                }
            } else {
                let openLanes = candidateLanes.subtracting(allyLanes)
                if !openLanes.isEmpty {
                    laneScore = 32
                    reasons.append("可补" + openLanes.sorted().joined(separator: "/") + "缺口")
                } else {
                    laneScore = 6
                    reasons.append("分路已被己方覆盖，仅作摇摆")
                }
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

            // 4. 对位克制（0-16）
            var counterScore = 0.0
            let laneOpponents = draft.enemyPicks.filter { enemyId in
                !Set(catalog.byId[enemyId]?.lanes ?? []).intersection(candidateLanes).isEmpty
            }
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

            // 5. 熟练度（0-6）
            let masteryScore: Double = draft.masteries.contains(hero.id) ? 6 : 0
            if masteryScore > 0 { reasons.append("你的熟练英雄") }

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
