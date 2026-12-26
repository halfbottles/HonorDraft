import Foundation
import UIKit
import Vision

/// 纯本地视觉识别：优先头像模板匹配（真实 BP 界面无英雄名），OCR 作为兜底。
/// 按归一化区域自动归类到 禁用 / 己方 / 敌方，只输出识别结果，不产生任何游戏输入
enum VisionRecognizer {

    private static let noiseWords = ["禁用", "己方", "我方", "敌方", "对手", "已选", "选将", "待选", "阵营", "王者", "峡谷", "对局", "时间", "VS", "vs"]

    static func recognize(
        image: UIImage,
        regions: ScanRegions,
        catalog: HeroCatalog,
        completion: @escaping (ScanResult) -> Void
    ) {
        HeroAvatarMatcher.recognize(image: image, regions: regions, catalog: catalog) { avatarResult in
            if !avatarResult.isEmpty {
                completion(avatarResult)
                return
            }
            recognizeByOCR(image: image, regions: regions, catalog: catalog, completion: completion)
        }
    }

    private static func recognizeByOCR(
        image: UIImage,
        regions: ScanRegions,
        catalog: HeroCatalog,
        completion: @escaping (ScanResult) -> Void
    ) {
        guard let cgImage = image.cgImage else {
            completion(ScanResult())
            return
        }

        let request = VNRecognizeTextRequest { req, _ in
            var result = ScanResult()
            guard let observations = req.results as? [VNRecognizedTextObservation] else {
                completion(result)
                return
            }

            var groups: [String: [ScanObservation]] = ["banned": [], "ally": [], "enemy": []]
            for obs in observations {
                guard let candidate = obs.topCandidates(1).first else { continue }
                let text = candidate.string
                let confidence = Float(candidate.confidence)
                guard confidence >= 0.30 else { continue }

                let cx = Double(obs.boundingBox.midX)
                let cyTop = 1.0 - Double(obs.boundingBox.midY)

                let zone: String?
                if regions.banned.contains(cx, cyTop) { zone = "banned" }
                else if regions.ally.contains(cx, cyTop) { zone = "ally" }
                else if regions.enemy.contains(cx, cyTop) { zone = "enemy" }
                else { zone = nil }
                guard let zone = zone else { continue }

                guard let hero = matchHero(text, in: catalog) else { continue }
                let item = ScanObservation(
                    id: hero.id,
                    heroId: hero.id,
                    name: hero.name,
                    confidence: Double(confidence),
                    x: cx,
                    y: cyTop
                )
                if !(groups[zone]?.contains(where: { $0.heroId == hero.id }) ?? true) {
                    groups[zone]?.append(item)
                }
            }

            result.banned = (groups["banned"] ?? []).sorted { $0.x < $1.x }
            result.ally = (groups["ally"] ?? []).sorted { $0.x < $1.x }
            result.enemy = (groups["enemy"] ?? []).sorted { $0.x < $1.x }
            result.frameSignature = signature(result)
            completion(result)
        }

        request.recognitionLevel = .fast
        request.recognitionLanguages = ["zh-Hans"]
        request.usesLanguageCorrection = false
        request.customWords = catalog.heroes.map { $0.name }
        request.minimumTextHeight = 0.015

        let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
        DispatchQueue.global(qos: .userInitiated).async {
            try? handler.perform([request])
        }
    }

    /// 清洗 OCR 文本并在英雄名表中做精确 / 容错匹配
    static func matchHero(_ raw: String, in catalog: HeroCatalog) -> Hero? {
        var cleaned = raw
        for word in noiseWords {
            cleaned = cleaned.replacingOccurrences(of: word, with: "")
        }
        cleaned = cleaned.filter { "\($0)".unicodeScalars.allSatisfy { scalar in
            (scalar.value >= 0x4E00 && scalar.value <= 0x9FFF) || (scalar.value >= 0x3400 && scalar.value <= 0x4DBF)
        } }
        guard !cleaned.isEmpty else { return nil }

        if let exact = catalog.heroes.first(where: { $0.name == cleaned }) {
            return exact
        }
        for hero in catalog.heroes {
            if cleaned.contains(hero.name), hero.name.count >= 2 {
                return hero
            }
        }
        if cleaned.count >= 2 {
            var best: Hero?
            var bestDistance = 2
            for hero in catalog.heroes where abs(hero.name.count - cleaned.count) <= 1 {
                let d = editDistance(cleaned, hero.name)
                if d < bestDistance {
                    bestDistance = d
                    best = hero
                }
            }
            if bestDistance <= 1 { return best }
        }
        return nil
    }

    private static func signature(_ result: ScanResult) -> String {
        let b = result.banned.map { $0.heroId }.joined(separator: ",")
        let a = result.ally.map { $0.heroId }.joined(separator: ",")
        let e = result.enemy.map { $0.heroId }.joined(separator: ",")
        return "B:\(b)|A:\(a)|E:\(e)"
    }

    static func editDistance(_ a: String, _ b: String) -> Int {
        let s = Array(a), t = Array(b)
        var prev = Array(0...t.count)
        for i in 1...s.count {
            var curr = Array(repeating: 0, count: t.count + 1)
            curr[0] = i
            for j in 1...t.count {
                let cost = s[i - 1] == t[j - 1] ? 0 : 1
                curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
            }
            prev = curr
        }
        return prev[t.count]
    }
}
