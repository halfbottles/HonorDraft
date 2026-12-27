import SwiftUI
import PhotosUI
import UIKit
import Foundation

// MARK: - 真值格式（与 PC 侧评测脚本一致，放入 App Documents/groundtruth.json）

struct GTLabel: Codable {
    let name: String
    let zone: String
    let x: Double
    let y: Double
    let r: Double?
}

struct GTImage: Codable {
    let file: String
    let labels: [GTLabel]
}

struct GTFile: Codable {
    let images: [GTImage]
}

// MARK: - 单张图片的状态

struct LocalEvalItem: Identifiable {
    let id = UUID()
    let file: String
    var url: URL?
    var image: UIImage?
    var thumb: UIImage?
    var result: ScanResult?
    var elapsed: Double = 0
    var gt: GTImage?
    var tp = 0
    var fp = 0
    var fn = 0
    var top1 = 0
    var missNames: [String] = []
    var wrongPairs: [String] = []
    var extraNames: [String] = []
    var evaluated = false
}

// MARK: - 本地评测数据模型

final class LocalImageModel: ObservableObject {
    @Published var items: [LocalEvalItem] = []
    @Published var isRunning = false
    @Published var isBusy = false
    @Published var status = "点「相册多选」或「读取 Documents」导入 BP 截图，再点「开始识别」。"
    @Published var progressText = ""
    @Published var elapsedTotal: Double = 0
    @Published var gtCount = 0
    @Published var hasGT = false

    let docsURL: URL = {
        FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
    }()

    // MARK: 读取 Documents

    func loadDocuments() {
        let exts: Set<String> = ["jpg", "jpeg", "png", "webp", "bmp", "heic"]
        let fm = FileManager.default
        let files = ((try? fm.contentsOfDirectory(at: docsURL, includingPropertiesForKeys: nil)) ?? [])
            .filter { exts.contains($0.pathExtension.lowercased()) && !$0.lastPathComponent.hasPrefix(".") }
            .sorted { $0.lastPathComponent.localizedStandardCompare($1.lastPathComponent) == .orderedAscending }
        let gtMap = loadGroundTruth()
        var newItems: [LocalEvalItem] = []
        for f in files {
            var it = LocalEvalItem(file: f.lastPathComponent)
            it.url = f
            it.gt = gtMap[f.lastPathComponent]
            newItems.append(it)
        }
        DispatchQueue.main.async {
            self.items = newItems
            self.hasGT = !gtMap.isEmpty
            self.gtCount = gtMap.count
            self.status = newItems.isEmpty
                ? "Documents 里没有图片。可把截图通过「文件」App 拷到 我的 iPad → 王者BP助手，再点「读取 Documents」。"
                : "已从 Documents 读取 \(newItems.count) 张图片" + (gtMap.isEmpty ? "（未发现 groundtruth.json，仅展示识别结果）" : "，其中 \(gtMap.count) 张含真值，可本机算准确率")
            self.progressText = ""
            self.elapsedTotal = 0
        }
        // 异步生成缩略图
        DispatchQueue.global(qos: .utility).async {
            for (i, it) in newItems.enumerated() {
                guard let url = it.url,
                      let img = Self.downsampledImage(at: url, maxPixel: 96) else { continue }
                DispatchQueue.main.async {
                    if i < self.items.count, self.items[i].file == it.file { self.items[i].thumb = img }
                }
            }
        }
    }

    private func loadGroundTruth() -> [String: GTImage] {
        let url = docsURL.appendingPathComponent("groundtruth.json")
        guard let data = try? Data(contentsOf: url),
              let parsed = try? JSONDecoder().decode(GTFile.self, from: data) else { return [:] }
        var map: [String: GTImage] = [:]
        for img in parsed.images { map[img.file] = img }
        return map
    }

    // MARK: 相册多选

    func addPicked(_ images: [UIImage]) {
        let base = items.count
        var added: [LocalEvalItem] = []
        for (i, img) in images.enumerated() {
            var it = LocalEvalItem(file: String(format: "相册-%03d.jpg", base + i + 1))
            it.image = img
            it.thumb = Self.thumbnail(of: img, maxPixel: 96)
            added.append(it)
        }
        DispatchQueue.main.async {
            self.items.append(contentsOf: added)
            self.status = added.isEmpty ? "没有读到相册图片" : "已加入 \(added.count) 张相册图片，点「开始识别」"
        }
    }

    // MARK: 清空

    func clearAll() {
        guard !isRunning else { return }
        items.removeAll()
        status = "已清空，可重新导入图片"
        progressText = ""
        elapsedTotal = 0
    }

    // MARK: 开始识别

    func startRecognition(regions: ScanRegions) {
        guard !isRunning else { return }
        let indices = items.indices.filter { items[$0].result == nil }
        guard !indices.isEmpty else {
            status = "所有图片都已识别；如需重算请先点「清空」再导入。"
            return
        }
        isRunning = true
        isBusy = true
        elapsedTotal = 0
        progressText = "准备识别 0/\(indices.count)"
        status = "正在本机逐张识别（单帧圆形头像匹配 + OCR 兜底）…"
        let catalog = HeroCatalog.shared
        let snapshot = items

        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self = self else { return }
            let tAll = CFAbsoluteTimeGetCurrent()
            for (k, idx) in indices.enumerated() {
                let item = snapshot[idx]
                guard let img = item.image ?? item.url.flatMap({ UIImage(contentsOfFile: $0.path) }) else {
                    DispatchQueue.main.async {
                        self.items[idx].result = ScanResult()
                        self.items[idx].elapsed = 0
                        self.progressText = "已处理 \(k + 1)/\(indices.count)（读取失败）"
                    }
                    continue
                }
                let t0 = CFAbsoluteTimeGetCurrent()
                let sem = DispatchSemaphore(value: 0)
                var result = ScanResult()
                VisionRecognizer.recognize(image: img, regions: regions, catalog: catalog) { r in
                    result = r
                    sem.signal()
                }
                sem.wait()
                let dt = CFAbsoluteTimeGetCurrent() - t0
                DispatchQueue.main.async {
                    self.items[idx].result = result
                    self.items[idx].elapsed = dt
                    if self.items[idx].gt != nil {
                        Self.evaluate(&self.items[idx])
                    }
                    self.progressText = "已识别 \(k + 1)/\(indices.count) · 本张 \(String(format: "%.1fs", dt))"
                }
                Thread.sleep(forTimeInterval: 0.02)
            }
            let total = CFAbsoluteTimeGetCurrent() - tAll
            DispatchQueue.main.async {
                self.isRunning = false
                self.isBusy = false
                self.elapsedTotal = total
                self.progressText = ""
                self.status = String(format: "识别完成：%d 张，总耗时 %.1f 秒（平均 %.2f 秒/张）",
                                     indices.count, total, total / Double(max(1, indices.count)))
            }
        }
    }

    // MARK: 单张评测（与 PC 侧规则对齐：按同区域近邻位置配对）

    static func evaluate(_ item: inout LocalEvalItem) {
        guard let gt = item.gt, let res = item.result else { return }
        var preds: [(zone: String, obs: ScanObservation)] = []
        preds.append(contentsOf: res.banned.map { ("banned", $0) })
        preds.append(contentsOf: res.ally.map { ("ally", $0) })
        preds.append(contentsOf: res.enemy.map { ("enemy", $0) })

        struct Pair { let gi: Int; let pi: Int; let d: Double }
        var pairs: [Pair] = []
        for (gi, lab) in gt.labels.enumerated() {
            for (pi, p) in preds.enumerated() where p.zone == lab.zone {
                let dx = p.obs.x - lab.x
                let dy = p.obs.y - lab.y
                let d = (dx * dx + dy * dy).squareRoot()
                let thr = max(0.022, 1.15 * (lab.r ?? 0.03))
                if d <= thr { pairs.append(Pair(gi: gi, pi: pi, d: d)) }
            }
        }
        pairs.sort { $0.d < $1.d }
        var usedG = Set<Int>()
        var usedP = Set<Int>()
        var matched: [(gi: Int, pi: Int)] = []
        for p in pairs where !usedG.contains(p.gi) && !usedP.contains(p.pi) {
            usedG.insert(p.gi)
            usedP.insert(p.pi)
            matched.append((p.gi, p.pi))
        }
        var top1 = 0
        var missNames: [String] = []
        var wrongPairs: [String] = []
        let matchedG = Dictionary(uniqueKeysWithValues: matched.map { ($0.gi, $0.pi) })
        for (gi, lab) in gt.labels.enumerated() {
            guard let pi = matchedG[gi] else {
                missNames.append(lab.name)
                continue
            }
            let p = preds[pi].obs
            if p.name == lab.name {
                top1 += 1
            } else {
                wrongPairs.append("\(lab.name)→\(p.name)(\(String(format: "%.2f", p.confidence)))")
            }
        }
        var extraNames: [String] = []
        for (pi, p) in preds.enumerated() where !usedP.contains(pi) {
            extraNames.append("\(p.obs.name)(\(String(format: "%.2f", p.obs.confidence)))")
        }
        item.tp = matched.count
        item.fp = preds.count - matched.count
        item.fn = gt.labels.count - matched.count
        item.top1 = top1
        item.missNames = missNames
        item.wrongPairs = wrongPairs
        item.extraNames = extraNames
        item.evaluated = true
    }

    // MARK: 汇总指标

    struct Totals {
        var images = 0
        var labels = 0
        var tp = 0
        var fp = 0
        var fn = 0
        var top1 = 0
        var precision: Double { tp + fp > 0 ? Double(tp) / Double(tp + fp) : 0 }
        var recall: Double { labels > 0 ? Double(tp) / Double(labels) : 0 }
        var top1Acc: Double { labels > 0 ? Double(top1) / Double(labels) : 0 }
        var top1GivenDetected: Double { tp > 0 ? Double(top1) / Double(tp) : 0 }
    }

    var totals: Totals {
        var t = Totals()
        for it in items where it.evaluated {
            t.images += 1
            t.labels += it.tp + it.fn
            t.tp += it.tp
            t.fp += it.fp
            t.fn += it.fn
            t.top1 += it.top1
        }
        return t
    }

    var recognizedCount: Int { items.filter { $0.result != nil }.count }

    // MARK: 导出报告

    func exportReport(regions: ScanRegions) -> URL? {
        struct ExportObs: Codable { let name: String; let confidence: Double; let x: Double; let y: Double }
        struct ExportResult: Codable { let banned: [ExportObs]; let ally: [ExportObs]; let enemy: [ExportObs] }
        struct ExportGT: Codable { let name: String; let zone: String; let x: Double; let y: Double }
        struct ExportItem: Codable {
            let file: String
            let elapsed: Double
            let result: ExportResult?
            let gt: [ExportGT]?
            let tp: Int
            let fp: Int
            let fn: Int
            let top1: Int
            let misses: [String]
            let wrong: [String]
            let extras: [String]
        }
        struct ExportTotals: Codable {
            let images: Int; let labels: Int; let tp: Int; let fp: Int; let fn: Int; let top1: Int
            let precision: Double; let recall: Double; let top1_accuracy: Double; let top1_given_detected: Double
        }
        struct ExportFile: Codable {
            let generatedAt: String
            let appVersion: String
            let device: String
            let totalElapsed: Double
            let totals: ExportTotals
            let items: [ExportItem]
        }
        let t = totals
        let formatter = ISO8601DateFormatter()
        let rows: [ExportItem] = items.map { it in
            let res = it.result.map { r in
                ExportResult(
                    banned: r.banned.map { ExportObs(name: $0.name, confidence: $0.confidence, x: $0.x, y: $0.y) },
                    ally: r.ally.map { ExportObs(name: $0.name, confidence: $0.confidence, x: $0.x, y: $0.y) },
                    enemy: r.enemy.map { ExportObs(name: $0.name, confidence: $0.confidence, x: $0.x, y: $0.y) }
                )
            }
            let gt = it.gt.map { g in g.labels.map { ExportGT(name: $0.name, zone: $0.zone, x: $0.x, y: $0.y) } }
            return ExportItem(file: it.file, elapsed: it.elapsed, result: res, gt: gt,
                              tp: it.tp, fp: it.fp, fn: it.fn, top1: it.top1,
                              misses: it.missNames, wrong: it.wrongPairs, extras: it.extraNames)
        }
        let version = Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "?"
        let file = ExportFile(
            generatedAt: formatter.string(from: Date()),
            appVersion: version,
            device: "\(UIDevice.current.model) / iOS \(UIDevice.current.systemVersion)",
            totalElapsed: elapsedTotal,
            totals: ExportTotals(images: t.images, labels: t.labels, tp: t.tp, fp: t.fp, fn: t.fn, top1: t.top1,
                                 precision: t.precision, recall: t.recall, top1_accuracy: t.top1Acc,
                                 top1_given_detected: t.top1GivenDetected),
            items: rows
        )
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        guard let data = try? encoder.encode(file) else { return nil }
        let url = docsURL.appendingPathComponent("local_eval_report.json")
        do {
            try data.write(to: url, options: .atomic)
            return url
        } catch {
            return nil
        }
    }

    // MARK: 图像工具

    static func thumbnail(of image: UIImage, maxPixel: CGFloat) -> UIImage? {
        let w = image.size.width, h = image.size.height
        guard w > 0, h > 0 else { return nil }
        let scale = min(1, maxPixel / max(w, h))
        if scale >= 1 { return image }
        let target = CGSize(width: w * scale, height: h * scale)
        let fmt = UIGraphicsImageRendererFormat.default()
        fmt.scale = 1
        fmt.opaque = true
        return UIGraphicsImageRenderer(size: target, format: fmt).image { _ in
            image.draw(in: CGRect(origin: .zero, size: target))
        }
    }

    static func downsampledImage(at url: URL, maxPixel: CGFloat) -> UIImage? {
        guard let src = UIImage(contentsOfFile: url.path) else { return nil }
        return thumbnail(of: src, maxPixel: maxPixel)
    }
}

// MARK: - 相册多选器（不需要相册权限，系统进程外选择）

struct MultiImagePicker: UIViewControllerRepresentable {
    let onPick: ([UIImage]) -> Void

    func makeCoordinator() -> Coordinator { Coordinator(onPick: onPick) }

    func makeUIViewController(context: Context) -> PHPickerViewController {
        var config = PHPickerConfiguration()
        config.filter = .images
        config.selectionLimit = 0
        config.preferredAssetRepresentationMode = .current
        let picker = PHPickerViewController(configuration: config)
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ uiViewController: PHPickerViewController, context: Context) {}

    final class Coordinator: NSObject, PHPickerViewControllerDelegate {
        let onPick: ([UIImage]) -> Void
        init(onPick: @escaping ([UIImage]) -> Void) { self.onPick = onPick }

        func picker(_ picker: PHPickerViewController, didFinishPicking results: [PHPickerResult]) {
            picker.dismiss(animated: true)
            guard !results.isEmpty else { return }
            let group = DispatchGroup()
            let lock = NSLock()
            var loaded: [(Int, UIImage)] = []
            for (i, r) in results.enumerated() {
                let provider = r.itemProvider
                guard provider.canLoadObject(ofClass: UIImage.self) else { continue }
                group.enter()
                provider.loadObject(ofClass: UIImage.self) { obj, _ in
                    if let img = obj as? UIImage {
                        lock.lock(); loaded.append((i, img)); lock.unlock()
                    }
                    group.leave()
                }
            }
            group.notify(queue: .main) {
                let imgs = loaded.sorted { $0.0 < $1.0 }.map { $0.1 }
                self.onPick(imgs)
            }
        }
    }
}

// MARK: - 界面

struct LocalImageView: View {
    @StateObject private var model = LocalImageModel()
    @State private var showPicker = false
    @State private var showExportAlert = false
    @State private var exportMessage = ""
    @Environment(\.presentationMode) private var presentationMode

    private let regions = ScanRegions.load()

    var body: some View {
        NavigationView {
            VStack(spacing: 0) {
                controls
                summaryCard
                Divider()
                itemList
            }
            .navigationTitle("本地图片识别")
            .navigationBarItems(leading: Button("关闭") { presentationMode.wrappedValue.dismiss() })
        }
        .navigationViewStyle(StackNavigationViewStyle())
        .sheet(isPresented: $showPicker) {
            MultiImagePicker { imgs in model.addPicked(imgs) }
        }
        .alert(isPresented: $showExportAlert) {
            Alert(title: Text("导出报告"), message: Text(exportMessage), dismissButton: .default(Text("好")))
        }
        .onAppear { if model.items.isEmpty { model.loadDocuments() } }
    }

    private var controls: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 10) {
                Button {
                    showPicker = true
                } label: {
                    Label("相册多选", systemImage: "photo.on.rectangle.angled")
                }
                .buttonStyle(BorderedButtonStyle())
                .disabled(model.isRunning)

                Button {
                    model.loadDocuments()
                } label: {
                    Label("读取 Documents", systemImage: "folder")
                }
                .buttonStyle(BorderedButtonStyle())
                .disabled(model.isRunning)

                Button {
                    model.startRecognition(regions: regions)
                } label: {
                    Label(model.isRunning ? "识别中…" : "开始识别", systemImage: "play.circle.fill")
                }
                .buttonStyle(BorderedProminentButtonStyle())
                .disabled(model.isRunning || model.items.isEmpty)

                Button {
                    if let url = model.exportReport(regions: regions) {
                        exportMessage = "已写入：\(url.lastPathComponent)\n路径：\(url.path)\n可通过「文件」App 或电脑取回。"
                    } else {
                        exportMessage = "导出失败：没有可写的数据。"
                    }
                    showExportAlert = true
                } label: {
                    Label("导出报告", systemImage: "square.and.arrow.up")
                }
                .buttonStyle(BorderedButtonStyle())
                .disabled(model.isRunning || model.items.isEmpty)

                Button("清空") { model.clearAll() }
                    .buttonStyle(BorderedButtonStyle())
                    .disabled(model.isRunning || model.items.isEmpty)
                Spacer()
            }
            Text(model.status)
                .font(.caption).foregroundColor(.accentColor)
                .fixedSize(horizontal: false, vertical: true)
            if model.isRunning || !model.progressText.isEmpty {
                ProgressView(value: Double(model.recognizedCount), total: Double(max(1, model.items.count)))
                Text(model.progressText).font(.caption2).foregroundColor(.secondary)
            }
            Text("说明：全部在本机离线识别（圆形头像模板匹配 + OCR 兜底），图片只从「相册」或本 App 的 Documents 读取，不上传。Documents 若放入 groundtruth.json，会自动按位置配对计算精确率 / 召回率 / Top1 准确率。")
                .font(.caption2).foregroundColor(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(14)
    }

    private var summaryCard: some View {
        let t = model.totals
        return VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 14) {
                Label("共 \(model.items.count) 张", systemImage: "photo.stack")
                Label("已识别 \(model.recognizedCount)", systemImage: "checkmark.circle")
                if model.elapsedTotal > 0 {
                    Label(String(format: "耗时 %.1fs", model.elapsedTotal), systemImage: "clock")
                    if !model.items.isEmpty {
                        Text(String(format: "平均 %.2fs/张", model.elapsedTotal / Double(max(1, model.items.count))))
                            .font(.caption).foregroundColor(.secondary)
                    }
                }
                Spacer()
            }
            .font(.subheadline)
            if t.images > 0 {
                HStack(spacing: 14) {
                    metricBox("图片", "\(t.images)")
                    metricBox("真值头像", "\(t.labels)")
                    metricBox("精确率", String(format: "%.2f%%", t.precision * 100), color: t.precision >= 0.99 ? .green : .orange)
                    metricBox("召回率", String(format: "%.2f%%", t.recall * 100), color: t.recall >= 0.99 ? .green : .orange)
                    metricBox("Top1 准确率", String(format: "%.2f%%", t.top1Acc * 100), color: t.top1Acc >= 0.99 ? .green : .orange)
                    metricBox("检出后Top1", String(format: "%.2f%%", t.top1GivenDetected * 100), color: .primary)
                    Spacer()
                }
            } else if model.hasGT {
                Text("已载入真值 \(model.gtCount) 张；识别完成后这里会显示精确率 / 召回率 / Top1。").font(.caption2).foregroundColor(.secondary)
            } else {
                Text("当前没有真值文件 groundtruth.json：可看每张图的识别结果与耗时；放入真值文件后自动出评测指标。").font(.caption2).foregroundColor(.secondary)
            }
        }
        .padding(.horizontal, 14).padding(.vertical, 10)
        .background(Color(UIColor.secondarySystemBackground))
    }

    private func metricBox(_ title: String, _ value: String, color: Color = .primary) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(title).font(.caption2).foregroundColor(.secondary)
            Text(value).font(.callout).fontWeight(.semibold).foregroundColor(color)
        }
    }

    private var itemList: some View {
        Group {
            if model.items.isEmpty {
                VStack(spacing: 10) {
                    Image(systemName: "photo.badge.plus").font(.largeTitle).foregroundColor(.secondary)
                    Text("还没有图片。点上方「相册多选」，或把截图放进本 App 的 Documents 后点「读取 Documents」。")
                        .font(.callout).foregroundColor(.secondary)
                        .multilineTextAlignment(.center)
                        .padding(.horizontal, 40)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 8) {
                        ForEach(model.items) { it in
                            itemRow(it: it)
                        }
                    }
                    .padding(12)
                }
            }
        }
    }

    private func itemRow(it: LocalEvalItem) -> some View {
        HStack(alignment: .top, spacing: 10) {
            Group {
                if let th = it.thumb {
                    Image(uiImage: th).resizable().scaledToFit()
                } else {
                    Image(systemName: "photo").foregroundColor(.secondary)
                }
            }
            .frame(width: 84, height: 54)
            .background(Color(UIColor.tertiarySystemBackground))
            .cornerRadius(6)
            .clipped()

            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 8) {
                    Text(it.file).font(.caption).fontWeight(.medium).lineLimit(1)
                    if let r = it.result {
                        Text("禁用 \(r.banned.count)/10 · 己方 \(r.ally.count)/5 · 敌方 \(r.enemy.count)/5")
                            .font(.caption2).foregroundColor(.secondary)
                        Text(String(format: "%.1fs", it.elapsed)).font(.caption2).foregroundColor(.secondary)
                    } else {
                        Text(model.isRunning ? "等待识别…" : "未识别").font(.caption2).foregroundColor(.secondary)
                    }
                    Spacer()
                    if it.evaluated {
                        if it.fn == 0 && it.fp == 0 && it.top1 == it.tp {
                            Label("全对", systemImage: "checkmark.seal.fill").font(.caption2).foregroundColor(.green)
                        } else {
                            Text("TP\(it.tp) FP\(it.fp) FN\(it.fn) Top1 \(it.top1)/\(it.tp + it.fn)")
                                .font(.caption2).foregroundColor(.orange)
                        }
                    }
                }
                if let r = it.result, !r.isEmpty {
                    Text(namesLine("禁", r.banned) + "   " + namesLine("我", r.ally) + "   " + namesLine("敌", r.enemy))
                        .font(.caption2).foregroundColor(.primary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if it.evaluated && !(it.fn == 0 && it.fp == 0 && it.top1 == it.tp) {
                    if !it.missNames.isEmpty {
                        Text("漏检：\(it.missNames.joined(separator: "、"))").font(.caption2).foregroundColor(.red)
                    }
                    if !it.wrongPairs.isEmpty {
                        Text("错认：\(it.wrongPairs.joined(separator: "、"))").font(.caption2).foregroundColor(.orange)
                    }
                    if !it.extraNames.isEmpty {
                        Text("多检：\(it.extraNames.joined(separator: "、"))").font(.caption2).foregroundColor(.purple)
                    }
                }
            }
        }
        .padding(8)
        .background(Color(UIColor.secondarySystemBackground))
        .cornerRadius(8)
    }

    private func namesLine(_ tag: String, _ obs: [ScanObservation]) -> String {
        obs.isEmpty ? "" : "[\(tag)] " + obs.map { $0.name }.joined(separator: " ")
    }
}
