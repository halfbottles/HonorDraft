import SwiftUI

struct ContentView: View {
    @StateObject private var catalog = HeroCatalog.shared
    @State private var draft = DraftState()
    @State private var search = ""
    @State private var laneFilter = "全部"
    @State private var showScanner = false
    @State private var showGuide: Bool = !UserDefaults.standard.bool(forKey: "honordraft.guideSeen")
    @State private var heroAction: Hero?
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

    private var hasDraftInput: Bool {
        !draft.banned.isEmpty || !draft.allyPicks.isEmpty || !draft.enemyPicks.isEmpty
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
            .navigationBarItems(
                leading: Button(action: { showGuide = true }) {
                    Label("操作指引", systemImage: "questionmark.circle")
                },
                trailing: HStack(spacing: 12) {
                    Button("自动扫描") { showScanner = true }
                    Button("重置") {
                        draft.reset()
                        lastScan = ScanResult()
                        scanStatus = "尚未开启自动识别"
                    }
                }
            )
        }
        .navigationViewStyle(StackNavigationViewStyle())
        .sheet(isPresented: $showScanner) {
            ScanView { result in applyScan(result) }
        }
        .sheet(item: $heroAction) { hero in
            heroActionSheet(hero)
        }
        .sheet(isPresented: $showGuide) {
            guideSheet
        }
    }

    private func applyScan(_ result: ScanResult) {
        draft.banned = Set(result.banned.map { $0.heroId })
        draft.allyPicks = result.ally.map { $0.heroId }
        draft.enemyPicks = result.enemy.map { $0.heroId }
        lastScan = result
        scanStatus = "自动识别：禁用 \(result.banned.count) · 己方 \(result.ally.count) · 敌方 \(result.enemy.count)"
    }

    private func dismissGuide() {
        showGuide = false
        UserDefaults.standard.set(true, forKey: "honordraft.guideSeen")
    }

    // MARK: - 首次使用引导

    private var guideSheet: some View {
        NavigationView {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("3 步开始使用").font(.title2).fontWeight(.bold)
                        Text("纯本机决策辅助：不连接游戏进程、不模拟点击、不上传画面。")
                            .font(.caption).foregroundColor(.secondary)
                    }

                    guideStep(number: "1", color: .accentColor, title: "录入本局 BP",
                              body: "点「自动扫描」把 iPad 对准另一台设备的选人界面，自动识别禁用与双方已选；识别不准时可「校准区域」或直接从相册选一张截图。也可点下方英雄格手动标记。")
                    guideStep(number: "2", color: .blue, title: "查看实时推荐",
                              body: "右侧 Top 8 会根据禁用、双方已选和你指定的分路实时重排，并展示分路 / 强度 / 协同 / 克制 / 熟练五项分数与推荐理由。")
                    guideStep(number: "3", color: .orange, title: "标记熟练英雄",
                              body: "点推荐卡片上的 ★ 标记自己擅长的英雄，可提升其推荐权重；长按或点按英雄格可随时增删状态。")

                    VStack(alignment: .leading, spacing: 8) {
                        Text("小提示").font(.subheadline).fontWeight(.medium)
                        Text("• 首次扫描请授予相机权限，并确认红（禁用）/ 蓝（己方）/ 橙（敌方）三个框覆盖正确区域。\n• 校准参数只保存在本机，下次自动沿用。\n• 随时点左上角「操作指引」重看本页。")
                            .font(.caption).foregroundColor(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .padding(12)
                    .background(Color(UIColor.secondarySystemBackground))
                    .cornerRadius(10)

                    Button(action: {
                        dismissGuide()
                        showScanner = true
                    }) {
                        Text("知道了，开始自动扫描")
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 6)
                    }
                    .buttonStyle(BorderedProminentButtonStyle())

                    Button("先看主界面") { dismissGuide() }
                        .frame(maxWidth: .infinity)
                        .buttonStyle(BorderedButtonStyle())
                }
                .padding(20)
            }
            .navigationTitle("操作指引")
            .navigationBarItems(trailing: Button("关闭") { dismissGuide() })
        }
        .navigationViewStyle(StackNavigationViewStyle())
    }

    private func guideStep(number: String, color: Color, title: String, body: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Text(number)
                .font(.headline).fontWeight(.bold).foregroundColor(.white)
                .frame(width: 26, height: 26)
                .background(color)
                .clipShape(Circle())
            VStack(alignment: .leading, spacing: 4) {
                Text(title).font(.subheadline).fontWeight(.semibold)
                Text(body).font(.caption).foregroundColor(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    // MARK: - 英雄点按操作面板

    private func heroActionSheet(_ hero: Hero) -> some View {
        let state = heroState(hero)
        return NavigationView {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    VStack(alignment: .leading, spacing: 6) {
                        HStack {
                            Text(hero.name).font(.title2).fontWeight(.bold)
                            if state != .none {
                                Text(state.label).font(.caption).fontWeight(.medium)
                                    .foregroundColor(state.color)
                                    .padding(.horizontal, 8).padding(.vertical, 3)
                                    .background(state.color.opacity(0.14)).cornerRadius(6)
                            }
                            if draft.masteries.contains(hero.id) {
                                Image(systemName: "star.fill").foregroundColor(.yellow)
                            }
                        }
                        Text("\(hero.role) · \(hero.lanes.joined(separator: "/")) · T\(hero.tier) · 胜率 \(String(format: "%.1f", hero.winRate))% · 禁率 \(String(format: "%.1f", hero.banRate))%")
                            .font(.caption).foregroundColor(.secondary)
                        Text("请选择要将此英雄标记到哪一类（已标记的可再次点按取消）")
                            .font(.caption2).foregroundColor(.secondary)
                    }

                    actionRow(title: "标记禁用", detail: "从推荐中排除该英雄", color: .red,
                              active: draft.banned.contains(hero.id)) {
                        if draft.banned.contains(hero.id) {
                            draft.banned.remove(hero.id)
                        } else {
                            setHero(hero, to: .banned)
                        }
                        heroAction = nil
                    }

                    actionRow(title: "己方选中", detail: "已选 \(draft.allyPicks.count)/5 · 用于计算协同与缺口", color: .blue,
                              active: draft.allyPicks.contains(hero.id)) {
                        if draft.allyPicks.contains(hero.id) {
                            draft.allyPicks.removeAll { $0 == hero.id }
                        } else if draft.allyPicks.count < 5 {
                            setHero(hero, to: .ally)
                        }
                        heroAction = nil
                    }

                    actionRow(title: "敌方选中", detail: "已选 \(draft.enemyPicks.count)/5 · 用于计算克制与威胁", color: .orange,
                              active: draft.enemyPicks.contains(hero.id)) {
                        if draft.enemyPicks.contains(hero.id) {
                            draft.enemyPicks.removeAll { $0 == hero.id }
                        } else if draft.enemyPicks.count < 5 {
                            setHero(hero, to: .enemy)
                        }
                        heroAction = nil
                    }

                    actionRow(title: draft.masteries.contains(hero.id) ? "取消熟练标记" : "标记熟练英雄",
                              detail: "提升该英雄在推荐中的权重（+6 分）", color: .yellow,
                              active: draft.masteries.contains(hero.id)) {
                        if draft.masteries.contains(hero.id) { draft.masteries.remove(hero.id) }
                        else { draft.masteries.insert(hero.id) }
                        heroAction = nil
                    }

                    if state != .none {
                        Button("清除此英雄的 BP 标记") {
                            draft.banned.remove(hero.id)
                            draft.allyPicks.removeAll { $0 == hero.id }
                            draft.enemyPicks.removeAll { $0 == hero.id }
                            heroAction = nil
                        }
                        .font(.caption)
                        .buttonStyle(BorderedButtonStyle())
                    }
                }
                .padding(18)
            }
            .navigationTitle("标记英雄")
            .navigationBarItems(trailing: Button("取消") { heroAction = nil })
        }
        .navigationViewStyle(StackNavigationViewStyle())
    }

    private func actionRow(title: String, detail: String, color: Color, active: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 10) {
                Circle().fill(active ? color : color.opacity(0.35)).frame(width: 10, height: 10)
                VStack(alignment: .leading, spacing: 2) {
                    HStack {
                        Text(title).font(.subheadline).fontWeight(.medium)
                        if active {
                            Text("当前").font(.caption2).foregroundColor(color)
                                .padding(.horizontal, 5).padding(.vertical, 1)
                                .background(color.opacity(0.14)).cornerRadius(4)
                        }
                    }
                    Text(detail).font(.caption2).foregroundColor(.secondary)
                }
                Spacer()
                Image(systemName: "chevron.right").font(.caption).foregroundColor(.secondary)
            }
            .padding(12)
            .background(Color(UIColor.secondarySystemBackground))
            .cornerRadius(10)
        }
        .buttonStyle(PlainButtonStyle())
    }

    private enum HeroMarkState {
        case none, banned, ally, enemy
        var label: String {
            switch self {
            case .none: return ""
            case .banned: return "禁用"
            case .ally: return "己方"
            case .enemy: return "敌方"
            }
        }
        var color: Color {
            switch self {
            case .none: return .secondary
            case .banned: return .red
            case .ally: return .blue
            case .enemy: return .orange
            }
        }
    }

    private func heroState(_ hero: Hero) -> HeroMarkState {
        if draft.banned.contains(hero.id) { return .banned }
        if draft.allyPicks.contains(hero.id) { return .ally }
        if draft.enemyPicks.contains(hero.id) { return .enemy }
        return .none
    }

    private func setHero(_ hero: Hero, to state: HeroMarkState) {
        draft.banned.remove(hero.id)
        draft.allyPicks.removeAll { $0 == hero.id }
        draft.enemyPicks.removeAll { $0 == hero.id }
        switch state {
        case .banned: draft.banned.insert(hero.id)
        case .ally: draft.allyPicks.append(hero.id)
        case .enemy: draft.enemyPicks.append(hero.id)
        case .none: break
        }
    }

    // MARK: - 左侧录入面板

    private var entryPanel: some View {
        VStack(alignment: .leading, spacing: 12) {
            statusBanner
            laneSection
            chipSection(title: "禁用", hint: "点英雄格 → 标记禁用", ids: Array(draft.banned).sorted(), color: .red) { id in draft.banned.remove(id) }
            chipSection(title: "己方已选 (\(draft.allyPicks.count)/5)", hint: "点英雄格 → 己方选中", ids: draft.allyPicks, color: .blue) { id in draft.allyPicks.removeAll { $0 == id } }
            chipSection(title: "敌方已选 (\(draft.enemyPicks.count)/5)", hint: "点英雄格 → 敌方选中", ids: draft.enemyPicks, color: .orange) { id in draft.enemyPicks.removeAll { $0 == id } }

            Divider()
            heroLibraryHeader
            searchBar
            ScrollView {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 92), spacing: 8)], spacing: 8) {
                    ForEach(filteredHeroes) { hero in
                        heroCell(hero)
                    }
                }
            }
            .frame(minHeight: 240, maxHeight: .infinity)
        }
    }

    private var statusBanner: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top, spacing: 8) {
                Image(systemName: "info.circle.fill").foregroundColor(.accentColor)
                VStack(alignment: .leading, spacing: 3) {
                    Text("第 1 步 · 录入本局 BP").font(.subheadline).fontWeight(.semibold)
                    Text("自动扫描识别另一台设备的 BP 画面，或点按英雄格手动标记。全部在本机完成，不操作游戏。")
                        .font(.caption).foregroundColor(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                    Text(scanStatus).font(.caption).foregroundColor(.accentColor)
                }
                Spacer()
            }
            HStack(spacing: 10) {
                Button(action: { showScanner = true }) {
                    Label("打开摄像头扫描", systemImage: "camera")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(BorderedProminentButtonStyle())

                Button(action: { showGuide = true }) {
                    Label("操作指引", systemImage: "questionmark.circle")
                }
                .buttonStyle(BorderedButtonStyle())
            }
        }
        .padding(12)
        .background(Color(UIColor.secondarySystemBackground))
        .cornerRadius(10)
    }

    private var laneSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text("指定分路（可选）").font(.headline)
                Text("只考虑你打算玩的位置").font(.caption2).foregroundColor(.secondary)
            }
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    ForEach([""] + catalog.lanes, id: \.self) { lane in
                        let title = lane.isEmpty ? "不限" : lane
                        Button(action: { draft.focusLane = lane }) {
                            Text(title).font(.caption).padding(.horizontal, 10).padding(.vertical, 6)
                                .background(draft.focusLane == lane ? Color.accentColor.opacity(0.18) : Color(UIColor.tertiarySystemBackground))
                                .cornerRadius(8)
                        }
                        .buttonStyle(PlainButtonStyle())
                    }
                }
            }
        }
    }

    private func chipSection(title: String, hint: String, ids: [String], color: Color, remove: @escaping (String) -> Void) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Circle().fill(color).frame(width: 8, height: 8)
                Text(title).font(.subheadline).fontWeight(.medium)
                Spacer()
                if !ids.isEmpty {
                    Button("清空") { ids.forEach(remove) }
                        .font(.caption)
                        .buttonStyle(PlainButtonStyle())
                }
            }
            if ids.isEmpty {
                Text(hint).font(.caption2).foregroundColor(.secondary)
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

    private var heroLibraryHeader: some View {
        HStack {
            Text("英雄库 · \(filteredHeroes.count) 位").font(.headline)
            Spacer()
            Text("点按标记 / 长按快捷菜单").font(.caption2).foregroundColor(.secondary)
        }
    }

    private var searchBar: some View {
        HStack(spacing: 8) {
            TextField("搜索英雄或职业", text: $search)
                .textFieldStyle(RoundedBorderTextFieldStyle())
            Picker("分路", selection: $laneFilter) {
                ForEach(["全部"] + catalog.lanes, id: \.self) { Text($0).tag($0) }
            }
            .frame(width: 110)
            .labelsHidden()
        }
    }

    private func heroCell(_ hero: Hero) -> some View {
        let state = heroState(hero)
        let isMastery = draft.masteries.contains(hero.id)
        return Button(action: { heroAction = hero }) {
            VStack(spacing: 3) {
                HStack(spacing: 2) {
                    Text(hero.name).font(.system(size: 13, weight: .medium))
                    if isMastery {
                        Image(systemName: "star.fill").font(.caption2).foregroundColor(.yellow)
                    }
                }
                Text(hero.lanes.joined(separator: "/")).font(.caption2).foregroundColor(.secondary)
                Text("T\(hero.tier) · \(String(format: "%.1f", hero.winRate))%").font(.caption2).foregroundColor(.secondary)
                if state != .none {
                    Text(state.label).font(.caption2).fontWeight(.medium).foregroundColor(state.color)
                }
            }
            .frame(maxWidth: .infinity, minHeight: 56)
            .padding(6)
            .background(state == .none ? Color(UIColor.secondarySystemBackground) : state.color.opacity(0.14))
            .overlay(
                RoundedRectangle(cornerRadius: 8)
                    .stroke(state == .none ? Color.clear : state.color.opacity(0.6), lineWidth: 1)
            )
            .cornerRadius(8)
        }
        .buttonStyle(PlainButtonStyle())
        .contextMenu {
            Button("禁用 \(hero.name)") { setHero(hero, to: .banned) }
            Button("己方选中 \(hero.name)") {
                if draft.allyPicks.count < 5 { setHero(hero, to: .ally) }
            }
            Button("敌方选中 \(hero.name)") {
                if draft.enemyPicks.count < 5 { setHero(hero, to: .enemy) }
            }
            Button(isMastery ? "取消熟练标记" : "标记熟练英雄") {
                if isMastery { draft.masteries.remove(hero.id) }
                else { draft.masteries.insert(hero.id) }
            }
        }
    }

    // MARK: - 右侧推荐面板

    private var recommendationPanel: some View {
        let diag = Recommender.diagnosis(in: catalog, draft: draft)
        return VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("第 2 步 · 推荐英雄 Top 8").font(.title3).fontWeight(.medium)
                Spacer()
                Text(catalog.season).font(.caption2).foregroundColor(.secondary)
            }
            Text("点按 ★ 标记熟练英雄可提升权重；分数越高越适合当前局势。")
                .font(.caption2).foregroundColor(.secondary)

            if !hasDraftInput {
                HStack(alignment: .top, spacing: 6) {
                    Image(systemName: "lightbulb").foregroundColor(.orange)
                    Text("尚未录入 BP，当前仅按综合强度排序；录入禁用与双方已选后，推荐会贴合本局局势。")
                        .font(.caption).foregroundColor(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .padding(10)
                .background(Color.orange.opacity(0.10))
                .cornerRadius(8)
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

            Text("评分权重：分路 32 · 强度 24 · 协同 22 · 克制 16 · 熟练 6")
                .font(.caption2).foregroundColor(.secondary)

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
