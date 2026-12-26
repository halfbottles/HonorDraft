import SwiftUI

struct ContentView: View {
    @StateObject private var catalog = HeroCatalog.shared
    @State private var draft = DraftState()
    @State private var search = ""
    @State private var laneFilter = "全部"
    @State private var showScanner = false
    @State private var lastScan = ScanResult()
    @State private var scanStatus = "尚未开启自动识别"
    @Environment(\.horizontalSizeClass) private var sizeClass

    private var filteredHeroes: [Hero] {
        catalog.heroes.filter { hero in
            let matchLane = laneFilter == "全部" || hero.lanes.contains(laneFilter)
            let matchSearch = search.isEmpty || hero.name.contains(search) || hero.role.contains(search)
            return matchLane && matchSearch
        }
    }

    private var recommendations: [ScoreBreakdown] {
        Recommender.rank(in: catalog, draft: draft, limit: 8)
    }

    var body: some View {
        NavigationView {
            Group {
                if sizeClass == .regular {
                    HStack(alignment: .top, spacing: 16) {
                        entryPanel
                            .frame(maxWidth: .infinity)
                        recommendationPanel
                            .frame(maxWidth: .infinity)
                    }
                    .padding(16)
                } else {
                    ScrollView {
                        VStack(spacing: 16) {
                            entryPanel
                            recommendationPanel
                        }
                        .padding(16)
                    }
                }
            }
            .navigationTitle("王者 BP 助手")
            .navigationBarItems(trailing: HStack(spacing: 12) {
                Button("自动扫描") { showScanner = true }
                Button("重置") {
                    draft.reset()
                    lastScan = ScanResult()
                    scanStatus = "尚未开启自动识别"
                }
            })
        }
        .navigationViewStyle(StackNavigationViewStyle())
        .sheet(isPresented: $showScanner) {
            ScanView { result in applyScan(result) }
        }
    }

    private func applyScan(_ result: ScanResult) {
        draft.banned = Set(result.banned.map { $0.heroId })
        draft.allyPicks = result.ally.map { $0.heroId }
        draft.enemyPicks = result.enemy.map { $0.heroId }
        lastScan = result
        scanStatus = "自动识别：禁用 \(result.banned.count) · 己方 \(result.ally.count) · 敌方 \(result.enemy.count)"
    }

    private var entryPanel: some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 6) {
                HStack {
                    Text("场外决策辅助 · 不连接游戏进程、不模拟任何操作")
                        .font(.caption)
                        .foregroundColor(.secondary)
                    Spacer()
                    Button("打开摄像头") { showScanner = true }
                        .font(.caption)
                        .buttonStyle(PlainButtonStyle())
                }
                Text(scanStatus).font(.caption2).foregroundColor(.accentColor)
            }

            VStack(alignment: .leading, spacing: 8) {
                Text("指定分路（可选）").font(.headline)
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 8) {
                        ForEach([""] + catalog.lanes, id: \.self) { lane in
                            let title = lane.isEmpty ? "不限" : lane
                            Button(action: { draft.focusLane = lane }) {
                                Text(title).font(.caption).padding(.horizontal, 10).padding(.vertical, 6)
                                    .background(draft.focusLane == lane ? Color.accentColor.opacity(0.18) : Color(UIColor.secondarySystemBackground))
                                    .cornerRadius(8)
                            }
                            .buttonStyle(PlainButtonStyle())
                        }
                    }
                }
            }

            chipSection(title: "禁用", ids: Array(draft.banned).sorted(), color: .red) { id in draft.banned.remove(id) }
            chipSection(title: "己方已选 (\(draft.allyPicks.count)/5)", ids: draft.allyPicks, color: .blue) { id in draft.allyPicks.removeAll { $0 == id } }
            chipSection(title: "敌方已选 (\(draft.enemyPicks.count)/5)", ids: draft.enemyPicks, color: .orange) { id in draft.enemyPicks.removeAll { $0 == id } }

            Divider()

            HStack {
                Text("英雄库 · \(filteredHeroes.count) 位").font(.headline)
                Spacer()
                Text("点击英雄选择操作").font(.caption).foregroundColor(.secondary)
            }

            HStack(spacing: 8) {
                TextField("搜索英雄或职业", text: $search)
                    .textFieldStyle(RoundedBorderTextFieldStyle())
                Picker("分路", selection: $laneFilter) {
                    ForEach(["全部"] + catalog.lanes, id: \.self) { Text($0).tag($0) }
                }
                .frame(width: 110)
                .labelsHidden()
            }

            ScrollView {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 92), spacing: 8)], spacing: 8) {
                    ForEach(filteredHeroes) { hero in
                        heroCell(hero)
                    }
                }
            }
            .frame(minHeight: 260, maxHeight: .infinity)
        }
    }

    private func chipSection(title: String, ids: [String], color: Color, remove: @escaping (String) -> Void) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Circle().fill(color).frame(width: 7, height: 7)
                Text(title).font(.subheadline).fontWeight(.medium)
                Spacer()
                if !ids.isEmpty {
                    Button("清空") { ids.forEach(remove) }
                        .font(.caption)
                        .buttonStyle(PlainButtonStyle())
                }
            }
            if ids.isEmpty {
                Text("暂未录入").font(.caption).foregroundColor(.secondary)
            } else {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 6) {
                        ForEach(ids, id: \.self) { id in
                            HStack(spacing: 4) {
                                Text(catalog.name(of: id)).font(.caption)
                                Image(systemName: "xmark.circle.fill").font(.caption2).foregroundColor(.secondary)
                            }
                            .padding(.horizontal, 8).padding(.vertical, 5)
                            .background(color.opacity(0.12))
                            .cornerRadius(7)
                            .onTapGesture { remove(id) }
                        }
                    }
                }
            }
        }
    }

    private func heroCell(_ hero: Hero) -> some View {
        let state = draft.banned.contains(hero.id) ? "禁用"
            : (draft.allyPicks.contains(hero.id) ? "己方"
            : (draft.enemyPicks.contains(hero.id) ? "敌方" : ""))
        return VStack(spacing: 3) {
            Text(hero.name).font(.system(size: 13, weight: .medium))
            Text(hero.lanes.joined(separator: "/")).font(.caption2).foregroundColor(.secondary)
            Text("T\(hero.tier) · \(String(format: "%.1f", hero.winRate))%").font(.caption2).foregroundColor(.secondary)
            if !state.isEmpty {
                Text(state).font(.caption2).fontWeight(.medium).foregroundColor(.accentColor)
            }
        }
        .frame(maxWidth: .infinity, minHeight: 56)
        .padding(6)
        .background(Color(UIColor.secondarySystemBackground))
        .cornerRadius(8)
        .contextMenu {
            Button("禁用 \(hero.name)") {
                draft.banned.insert(hero.id)
                draft.allyPicks.removeAll { $0 == hero.id }
                draft.enemyPicks.removeAll { $0 == hero.id }
            }
            Button("己方选中 \(hero.name)") {
                if draft.allyPicks.count < 5 && !draft.allyPicks.contains(hero.id) {
                    draft.allyPicks.append(hero.id)
                    draft.banned.remove(hero.id)
                    draft.enemyPicks.removeAll { $0 == hero.id }
                }
            }
            Button("敌方选中 \(hero.name)") {
                if draft.enemyPicks.count < 5 && !draft.enemyPicks.contains(hero.id) {
                    draft.enemyPicks.append(hero.id)
                    draft.banned.remove(hero.id)
                    draft.allyPicks.removeAll { $0 == hero.id }
                }
            }
            Button(draft.masteries.contains(hero.id) ? "取消熟练标记" : "标记熟练英雄") {
                if draft.masteries.contains(hero.id) { draft.masteries.remove(hero.id) }
                else { draft.masteries.insert(hero.id) }
            }
        }
    }

    private var recommendationPanel: some View {
        let diag = Recommender.diagnosis(in: catalog, draft: draft)
        return VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("推荐英雄 Top 8").font(.title3).fontWeight(.medium)
                Spacer()
                Text(catalog.season).font(.caption2).foregroundColor(.secondary)
            }

            VStack(alignment: .leading, spacing: 6) {
                Text("己方缺口：" + (diag.missing.isEmpty ? "功能齐全" : diag.missing.map { catalog.tagLabel($0) }.joined(separator: "、")))
                    .font(.caption)
                Text("敌方威胁：" + (diag.threats.isEmpty ? "暂无明显特征" : diag.threats.map { catalog.tagLabel($0) }.joined(separator: "、")))
                    .font(.caption)
            }
            .padding(10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Color(UIColor.secondarySystemBackground))
            .cornerRadius(8)

            ScrollView {
                LazyVStack(spacing: 10) {
                    ForEach(Array(recommendations.enumerated()), id: \.element.id) { index, item in
                        recommendationCard(rank: index + 1, item: item)
                    }
                }
            }
        }
    }

    private func recommendationCard(rank: Int, item: ScoreBreakdown) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("#\(rank)").font(.headline).foregroundColor(.accentColor)
                Text(item.hero.name).font(.title3).fontWeight(.medium)
                Text(item.hero.role).font(.caption).padding(.horizontal, 6).padding(.vertical, 2)
                    .background(Color(UIColor.tertiarySystemBackground)).cornerRadius(5)
                Text(item.hero.lanes.joined(separator: "/")).font(.caption).foregroundColor(.secondary)
                Spacer()
                Text(String(format: "%.1f", item.total)).font(.title3).fontWeight(.medium)
                Button(action: {
                    if draft.masteries.contains(item.hero.id) { draft.masteries.remove(item.hero.id) }
                    else { draft.masteries.insert(item.hero.id) }
                }) {
                    Image(systemName: draft.masteries.contains(item.hero.id) ? "star.fill" : "star")
                        .foregroundColor(.yellow)
                }
                .buttonStyle(PlainButtonStyle())
            }

            HStack(spacing: 6) {
                scoreBar("分路", item.laneScore, 32)
                scoreBar("强度", item.powerScore, 24)
                scoreBar("协同", item.synergyScore, 22)
                scoreBar("克制", item.counterScore, 16)
                scoreBar("熟练", item.masteryScore, 6)
            }

            Text(item.reasons.joined(separator: " · "))
                .font(.caption)
                .foregroundColor(.secondary)
                .fixedSize(horizontal: false, vertical: true)

            Text("难度 \(item.hero.difficulty)/5 · 禁率 \(String(format: "%.1f", item.hero.banRate))%")
                .font(.caption2)
                .foregroundColor(.secondary)
        }
        .padding(12)
        .background(Color(UIColor.secondarySystemBackground))
        .cornerRadius(10)
    }

    private func scoreBar(_ label: String, _ value: Double, _ maxValue: Double) -> some View {
        VStack(spacing: 3) {
            Text("\(label) \(Int(value))").font(.caption2).foregroundColor(.secondary)
            GeometryReader { geo in
                ZStack(alignment: .leading) {
                    Rectangle().fill(Color(UIColor.tertiarySystemFill)).frame(height: 4).cornerRadius(2)
                    Rectangle().fill(Color.accentColor).frame(width: geo.size.width * CGFloat(value / maxValue), height: 4).cornerRadius(2)
                }
            }
            .frame(height: 4)
        }
        .frame(maxWidth: .infinity)
    }
}
