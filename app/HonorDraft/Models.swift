import Foundation

struct Hero: Codable, Identifiable {
    let id: String
    let name: String
    let lanes: [String]
    let role: String
    let tier: Int
    let winRate: Double
    let banRate: Double
    let difficulty: Int
    let tags: [String]
    let counters: [String]
    let synergies: [String]
}

struct HeroCatalogData: Codable {
    let schemaVersion: Int
    let season: String
    let notice: String
    let lanes: [String]
    let tags: [String: String]
    let heroes: [Hero]
}

struct DraftState {
    var banned: Set<String> = []
    var allyPicks: [String] = []
    var enemyPicks: [String] = []
    var masteries: Set<String> = []
    var focusLane: String = ""

    mutating func reset() {
        banned.removeAll()
        allyPicks.removeAll()
        enemyPicks.removeAll()
        focusLane = ""
    }

    var allPickedOrBanned: Set<String> {
        var s = banned
        s.formUnion(allyPicks)
        s.formUnion(enemyPicks)
        return s
    }
}

struct ScoreBreakdown: Identifiable {
    var id: String { hero.id }
    let hero: Hero
    let laneScore: Double
    let powerScore: Double
    let synergyScore: Double
    let counterScore: Double
    let masteryScore: Double
    let total: Double
    let reasons: [String]
}

/// 归一化矩形（0...1，原点左上），可持久化
struct NormRect: Codable, Equatable {
    var x: Double
    var y: Double
    var w: Double
    var h: Double

    func contains(_ px: Double, _ py: Double) -> Bool {
        px >= x && px <= x + w && py >= y && py <= y + h
    }
}

struct ScanRegions: Codable, Equatable {
    var banned: NormRect
    var ally: NormRect
    var enemy: NormRect

    static let `default` = ScanRegions(
        banned: NormRect(x: 0.02, y: 0.06, w: 0.96, h: 0.20),
        ally: NormRect(x: 0.02, y: 0.30, w: 0.46, h: 0.42),
        enemy: NormRect(x: 0.52, y: 0.30, w: 0.46, h: 0.42)
    )
}

struct ScanObservation: Identifiable, Equatable {
    let id: String
    let heroId: String
    let name: String
    let confidence: Double
    let x: Double
    let y: Double
}

struct ScanResult: Equatable {
    var banned: [ScanObservation] = []
    var ally: [ScanObservation] = []
    var enemy: [ScanObservation] = []
    var frameSignature: String = ""

    var isEmpty: Bool {
        banned.isEmpty && ally.isEmpty && enemy.isEmpty
    }
}
