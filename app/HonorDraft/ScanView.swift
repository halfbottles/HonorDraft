import AVFoundation
import SwiftUI
import UIKit

extension ScanRegions {
    private static let storeKey = "honordraft.scanRegions"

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
    @State private var status = "准备扫描"
    @State private var showCalibration = false
    @State private var showPhotoPicker = false
    @Environment(\.presentationMode) private var presentationMode

    let onApply: (ScanResult) -> Void

    var body: some View {
        NavigationView {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    Text("将 iPad 摄像头对准另一台设备的 BP 界面，自动识别禁用与双方已选英雄。只识别并给出推荐，不操作游戏。")
                        .font(.caption)
                        .foregroundColor(.secondary)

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

                    HStack(spacing: 10) {
                        Button(scanner.isRunning ? "暂停扫描" : "开始自动扫描") {
                            if scanner.isRunning { scanner.stop() }
                            else { scanner.start() }
                        }
                        .buttonStyle(BorderedButtonStyle())

                        Button("从相册识别一张") { showPhotoPicker = true }
                            .buttonStyle(BorderedButtonStyle())

                        Spacer()
                        Button("校准区域") { showCalibration.toggle() }
                            .buttonStyle(PlainButtonStyle())
                    }

                    Text(status).font(.caption).foregroundColor(.secondary)

                    if showCalibration {
                        calibrationPanel
                    }

                    VStack(alignment: .leading, spacing: 6) {
                        resultLine("禁用", lastResult.banned, color: .red)
                        resultLine("己方", lastResult.ally, color: .blue)
                        resultLine("敌方", lastResult.enemy, color: .orange)
                    }
                    .padding(10)
                    .background(Color(UIColor.secondarySystemBackground))
                    .cornerRadius(8)
                }
                .padding(16)
            }
            .navigationTitle("自动识别 BP")
            .navigationBarItems(leading: Button("取消") { presentationMode.wrappedValue.dismiss() },
                                trailing: Button("应用结果") {
                                    onApply(lastResult)
                                    presentationMode.wrappedValue.dismiss()
                                }.disabled(lastResult.isEmpty))
        }
        .navigationViewStyle(StackNavigationViewStyle())
        .sheet(isPresented: $showPhotoPicker) {
            PhotoPicker { image in
                handleStillImage(image)
            }
        }
        .onAppear {
            scanner.regions = regions
            scanner.catalog = HeroCatalog.shared
            scanner.onStatus = { status = $0 }
            scanner.onResult = { result in
                lastResult = result
                status = "已识别：禁用 \(result.banned.count) · 己方 \(result.ally.count) · 敌方 \(result.enemy.count)"
                onApply(result)
            }
        }
        .onDisappear {
            scanner.stop()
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
            Text("区域校准（按当前 BP 界面调整，保存到本机）").font(.subheadline).fontWeight(.medium)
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
                    ? "未识别到英雄名，可调整区域校准或改用手点录入"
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
