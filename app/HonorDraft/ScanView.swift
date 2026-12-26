import AVFoundation
import SwiftUI
import UIKit

extension ScanRegions {
    private static let storeKey = "honordraft.scanRegions.v3"

    static func load() -> ScanRegions {
        guard let data = UserDefaults.standard.data(forKey: storeKey),
              let saved = try? JSONDecoder().decode(ScanRegions.self, from: data) else {
            return .default
        }
        return saved
    }

    func save() {
        if let data = try? JSONEncoder().encode(self) {
            UserDefaults.standard.set(data, forKey: ScanRegions.storeKey)
        }
    }
}

struct PreviewContainer: UIViewRepresentable {
    let session: AVCaptureSession

    func makeUIView(context: Context) -> CameraPreviewLayerView {
        CameraPreviewLayerView(session: session)
    }

    func updateUIView(_ uiView: CameraPreviewLayerView, context: Context) {}
}

final class CameraPreviewLayerView: UIView {
    private let previewLayer = AVCaptureVideoPreviewLayer()

    init(session: AVCaptureSession) {
        super.init(frame: .zero)
        previewLayer.session = session
        previewLayer.videoGravity = .resizeAspect
        layer.addSublayer(previewLayer)
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    override func layoutSubviews() {
        super.layoutSubviews()
        previewLayer.frame = bounds
    }
}

struct ScanView: View {
    @StateObject private var scanner = CameraScanner()
    @State private var regions = ScanRegions.load()
    @State private var lastResult = ScanResult()
    @State private var progress: DraftTracker.Progress?
    @State private var status = "点击下方「开始自动扫描」并允许使用相机；识别结果会自动回填到主界面。"
    @State private var showCalibration = false
    @State private var showPhotoPicker = false
    @Environment(\.presentationMode) private var presentationMode

    let onApply: (ScanResult) -> Void

    var body: some View {
        NavigationView {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    instructionText
                    previewArea
                    controlBar
                    statusBanner
                    if let p = progress {
                        trackerBanner(p)
                    }
                    if showCalibration {
                        calibrationPanel
                    }
                    resultSummary
                }
                .padding(16)
            }
            .navigationTitle("自动识别 BP")
            .navigationBarItems(leading: cancelButton, trailing: applyButton)
        }
        .navigationViewStyle(StackNavigationViewStyle())
        .sheet(isPresented: $showPhotoPicker) {
            PhotoPicker { image in handleStillImage(image) }
        }
        .onAppear { bindScanner() }
        .onDisappear { scanner.stop() }
    }

    private var instructionText: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("操作步骤").font(.subheadline).fontWeight(.semibold)
            Text("① 把 iPad 对准另一台设备的 BP 界面 → ② 点「开始自动扫描」后保持对准：从禁用阶段一直扫到逐个选人，程序会跨帧累计证据（单帧漏检/误检会被多帧投票纠正）→ ③ 若红框没对齐禁用区，点「校准区域」调整 → ④ 识别结果自动回填，点右上角「应用结果」返回。")
                .font(.caption).foregroundColor(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            Text("红框 = 中央禁用区 · 蓝框 = 左侧己方 · 橙框 = 右侧敌方。连续视频增强：同一英雄至少跨 2 帧稳定出现才确认；已确认的禁用/已选在个别帧漏检时保持不丢。纯本机头像识别，不操作游戏。")
                .font(.caption2).foregroundColor(.accentColor)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(10)
        .background(Color(UIColor.secondarySystemBackground))
        .cornerRadius(8)
    }

    private var statusBanner: some View {
        HStack(alignment: .top, spacing: 6) {
            Image(systemName: "dot.radiowaves.left.and.right").foregroundColor(.accentColor)
            Text(status).font(.caption).foregroundColor(.primary)
                .fixedSize(horizontal: false, vertical: true)
            Spacer()
        }
        .padding(10)
        .background(Color.accentColor.opacity(0.10))
        .cornerRadius(8)
    }

    private var previewArea: some View {
        GeometryReader { geo in
            ZStack(alignment: .topLeading) {
                PreviewContainer(session: scanner.session)
                    .frame(width: geo.size.width, height: geo.size.height)
                regionOverlay(rect: regions.banned, in: geo.size, color: .red, title: "禁用")
                regionOverlay(rect: regions.ally, in: geo.size, color: .blue, title: "己方")
                regionOverlay(rect: regions.enemy, in: geo.size, color: .orange, title: "敌方")
            }
        }
        .frame(height: 300)
        .background(Color.black.opacity(0.05))
        .cornerRadius(10)
    }

    private var controlBar: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                Button(scanner.isRunning ? "暂停扫描" : "开始自动扫描") {
                    if scanner.isRunning { scanner.stop() } else { scanner.start() }
                }
                .buttonStyle(BorderedProminentButtonStyle())

                Button("相册截图识别") { showPhotoPicker = true }
                    .buttonStyle(BorderedButtonStyle())
            }
            HStack(spacing: 8) {
                Button(showCalibration ? "收起校准" : "校准区域") { showCalibration.toggle() }
                    .buttonStyle(BorderedButtonStyle())

                Button("重置累计") { scanner.resetTracking() }
                    .buttonStyle(BorderedButtonStyle())

                Text("重置累计 = 清空跨帧证据，新开一局时点")
                    .font(.caption2).foregroundColor(.secondary)
            }
        }
    }

    /// 连续视频增强状态条：展示当前帧号、单帧原始检出、跨帧确认结果与阶段
    private func trackerBanner(_ p: DraftTracker.Progress) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 6) {
                Image(systemName: "waveform.path.ecg").foregroundColor(.green)
                Text("连续视频增强 · \(scanner.isRunning ? p.stage : "已暂停（累计保留，可继续或重置）")")
                    .font(.caption).fontWeight(.medium)
                Spacer()
                Text("已扫 \(p.frameCount) 帧").font(.caption2).foregroundColor(.secondary)
            }
            Text("单帧原始：禁用 \(p.rawBanned) · 己方 \(p.rawAlly) · 敌方 \(p.rawEnemy)   →   多帧确认：禁用 \(p.stableBanned)/10 · 己方 \(p.stableAlly)/5 · 敌方 \(p.stableEnemy)/5")
                .font(.caption2).foregroundColor(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(10)
        .background(Color.green.opacity(0.10))
        .cornerRadius(8)
    }

    private var cancelButton: some View {
        Button("取消") { presentationMode.wrappedValue.dismiss() }
    }

    private var applyButton: some View {
        Button("应用结果") {
            onApply(lastResult)
            presentationMode.wrappedValue.dismiss()
        }
        .disabled(lastResult.isEmpty)
    }

    private var resultSummary: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("本次识别结果（跨帧确认后实时回填主界面）").font(.subheadline).fontWeight(.medium)
            resultLine("禁用", lastResult.banned, color: .red)
            resultLine("己方", lastResult.ally, color: .blue)
            resultLine("敌方", lastResult.enemy, color: .orange)
            if lastResult.isEmpty {
                Text("尚未识别到英雄：可先点「开始自动扫描」，或「校准区域」让三个框对准 BP 面板，也可改为主界面手动点选英雄。")
                    .font(.caption2).foregroundColor(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(10)
        .background(Color(UIColor.secondarySystemBackground))
        .cornerRadius(8)
    }

    private func bindScanner() {
        scanner.regions = regions
        scanner.catalog = HeroCatalog.shared
        scanner.onStatus = { status = $0 }
        scanner.onProgress = { p in progress = p }
        scanner.onResult = { result in
            lastResult = result
            guard !result.isEmpty else {
                status = "已清空累计，等待重新识别下一帧"
                return
            }
            status = "多帧确认：禁用 \(result.banned.count) · 己方 \(result.ally.count) · 敌方 \(result.enemy.count)"
            onApply(result)
        }
    }

    private func regionOverlay(rect: NormRect, in size: CGSize, color: Color, title: String) -> some View {
        let fit = aspectFitRect(in: size)
        let x = fit.minX + rect.x * fit.width
        let y = fit.minY + rect.y * fit.height
        let w = rect.w * fit.width
        let h = rect.h * fit.height
        return ZStack(alignment: .topLeading) {
            Rectangle()
                .fill(color.opacity(0.08))
                .overlay(Rectangle().stroke(color, lineWidth: 1.5))
            Text(title).font(.caption2).foregroundColor(color).padding(4)
        }
        .frame(width: w, height: h)
        .position(x: x + w / 2, y: y + h / 2)
    }

    /// 摄像头 16:9 画面在预览视图中的等比显示区域
    private func aspectFitRect(in viewSize: CGSize) -> CGRect {
        let imageSize = CGSize(width: 16, height: 9)
        let scale = min(viewSize.width / imageSize.width, viewSize.height / imageSize.height)
        let w = imageSize.width * scale
        let h = imageSize.height * scale
        return CGRect(x: (viewSize.width - w) / 2, y: (viewSize.height - h) / 2, width: w, height: h)
    }

    private var calibrationPanel: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("区域校准：拖动 x/y/w/h 滑块，让红框覆盖中央上下两排禁用头像，蓝/橙框分别贴合左右两侧队员区；设置自动保存到本机。")
                .font(.caption).foregroundColor(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            regionSliders("禁用区", color: .red, binding: $regions.banned)
            regionSliders("己方区", color: .blue, binding: $regions.ally)
            regionSliders("敌方区", color: .orange, binding: $regions.enemy)
            Button("恢复默认区域") {
                regions = .default
                regions.save()
                scanner.regions = regions
            }
            .buttonStyle(PlainButtonStyle())
        }
        .padding(10)
        .background(Color(UIColor.secondarySystemBackground))
        .cornerRadius(8)
    }

    private func regionSliders(_ title: String, color: Color, binding: Binding<NormRect>) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title).font(.caption).foregroundColor(color)
            sliderRow("x", binding.x, 0, 0.95)
            sliderRow("y", binding.y, 0, 0.95)
            sliderRow("w", binding.w, 0.05, 1)
            sliderRow("h", binding.h, 0.05, 1)
        }
        .onChange(of: binding.wrappedValue) { _ in
            regions.save()
            scanner.regions = regions
        }
    }

    private func sliderRow(_ label: String, _ value: Binding<Double>, _ min: Double, _ max: Double) -> some View {
        HStack {
            Text(label).font(.caption2).frame(width: 14)
            Slider(value: value, in: min...max)
            Text(String(format: "%.2f", value.wrappedValue)).font(.caption2).frame(width: 36)
        }
    }

    private func resultLine(_ title: String, _ items: [ScanObservation], color: Color) -> some View {
        HStack(alignment: .top) {
            Text(title).font(.caption).foregroundColor(color).frame(width: 34, alignment: .leading)
            Text(items.isEmpty ? "未识别" : items.map { $0.name }.joined(separator: "、"))
                .font(.caption)
            Spacer()
        }
    }

    private func handleStillImage(_ image: UIImage) {
        VisionRecognizer.recognize(image: image, regions: regions, catalog: HeroCatalog.shared) { result in
            DispatchQueue.main.async {
                lastResult = result
                status = result.isEmpty
                    ? "未识别到英雄头像：请对准禁用阶段圆形头像，或调整区域校准 / 改用手点录入"
                    : "已识别：禁用 \(result.banned.count) · 己方 \(result.ally.count) · 敌方 \(result.enemy.count)"
                if !result.isEmpty { onApply(result) }
            }
        }
    }
}

struct PhotoPicker: UIViewControllerRepresentable {
    let onPick: (UIImage) -> Void

    func makeCoordinator() -> Coordinator { Coordinator(onPick: onPick) }

    func makeUIViewController(context: Context) -> UIImagePickerController {
        let picker = UIImagePickerController()
        picker.sourceType = .photoLibrary
        picker.modalPresentationStyle = .fullScreen
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ uiViewController: UIImagePickerController, context: Context) {}

    final class Coordinator: NSObject, UINavigationControllerDelegate, UIImagePickerControllerDelegate {
        let onPick: (UIImage) -> Void
        init(onPick: @escaping (UIImage) -> Void) { self.onPick = onPick }

        func imagePickerController(_ picker: UIImagePickerController, didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]) {
            if let image = info[.originalImage] as? UIImage { onPick(image) }
            picker.dismiss(animated: true)
        }
    }
}
