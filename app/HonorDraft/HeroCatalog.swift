import Combine
import Foundation

final class HeroCatalog: ObservableObject {
    static let shared = HeroCatalog()

    let heroes: [Hero]
    let byId: [String: Hero]
    let lanes: [String]
    let tagNames: [String: String]
    let season: String
    let notice: String

    init() {
        guard let url = Bundle.main.url(forResource: "heroes", withExtension: "json"),
              let data = try? Data(contentsOf: url),
              let decoded = try? JSONDecoder().decode(HeroCatalogData.self, from: data) else {
            fatalError("heroes.json 缺失或格式错误，请确认 Resources 已打包进 App bundle")
        }
        self.heroes = decoded.heroes
        self.byId = Dictionary(uniqueKeysWithValues: decoded.heroes.map { ($0.id, $0) })
        self.lanes = decoded.lanes
        self.tagNames = decoded.tags
        self.season = decoded.season
        self.notice = decoded.notice
    }

    func name(of id: String) -> String {
        byId[id]?.name ?? id
    }

    func tagLabel(_ tag: String) -> String {
        tagNames[tag] ?? tag
    }
}
