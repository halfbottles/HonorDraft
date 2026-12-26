import AVFoundation
import Combine
import CoreImage
import CoreMedia
import UIKit

/// 摄像头自动取帧 + 连续视频增强判断
///
/// 从禁用阶段到逐个选人的整个 BP 过程持续取帧：
/// 每帧识别结果先交给 `DraftTracker` 做跨帧证据累计（多帧投票确认、已确认项保持），
/// 只有稳定结果发生变化时才回填主界面，单帧误检不会立刻改写阵容、单帧漏检也不会冲掉已选英雄。
/// 仅采集图像并输出识别文本，不向任何设备发送控制指令
final class CameraScanner: NSObject, ObservableObject, AVCaptureVideoDataOutputSampleBufferDelegate {

    let session = AVCaptureSession()
    let tracker = DraftTracker()
    private let videoOutput = AVCaptureVideoDataOutput()
    private let workQueue = DispatchQueue(label: "com.honordraft.camera", qos: .userInitiated)
    private let trackQueue = DispatchQueue(label: "com.honordraft.tracker", qos: .userInitiated)
    private let ciContext = CIContext(options: nil)
    private var lastFrameTime = Date.distantPast
    private var busy = false
    private var lastEmittedSignature = ""
    private let interval: TimeInterval

    var regions: ScanRegions = .default
    var catalog: HeroCatalog = .shared
    var onResult: ((ScanResult) -> Void)?
    var onProgress: ((DraftTracker.Progress) -> Void)?
    var onStatus: ((String) -> Void)?
    @Published private(set) var isRunning = false

    init(interval: TimeInterval = 1.2) {
        self.interval = interval
        super.init()
    }

    func start() {
        guard !isRunning else { return }
        session.beginConfiguration()
        session.sessionPreset = .medium
        if session.inputs.isEmpty {
            guard let device = AVCaptureDevice.default(for: .video),
                  let input = try? AVCaptureDeviceInput(device: device),
                  session.canAddInput(input) else {
                onStatus?("无法打开摄像头，请检查相机权限")
                return
            }
            session.addInput(input)
        }
        if session.outputs.isEmpty {
            videoOutput.videoSettings = [
                kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA
            ]
            videoOutput.alwaysDiscardsLateVideoFrames = true
            videoOutput.setSampleBufferDelegate(self, queue: workQueue)
            if session.canAddOutput(videoOutput) {
                session.addOutput(videoOutput)
            }
        }
        session.commitConfiguration()
        isRunning = true
        workQueue.async { [weak self] in
            self?.busy = false
            self?.lastFrameTime = .distantPast
            self?.session.startRunning()
        }
        onStatus?("连续识别已开启：每 \(String(format: "%.1f", interval)) 秒取一帧，跨帧累计证据（禁用 → 逐个选人全程持续）")
    }

    func stop() {
        guard isRunning else { return }
        isRunning = false
        workQueue.async { [weak self] in self?.session.stopRunning() }
        onStatus?("已暂停扫描（累计结果保留，可继续或重置累计）")
    }

    /// 手动清空跨帧累计证据（重新开始一局、或页面关闭时）
    func resetTracking() {
        trackQueue.async { [weak self] in
            guard let self = self else { return }
            self.tracker.reset()
            self.lastEmittedSignature = ""
            let empty = self.tracker.currentSnapshot()
            DispatchQueue.main.async {
                self.onResult?(empty)
                self.onProgress?(self.tracker.progress(for: empty))
                self.onStatus?("已清空累计，等待重新识别下一帧")
            }
        }
    }

    func captureOutput(
        _ output: AVCaptureOutput,
        didOutput sampleBuffer: CMSampleBuffer,
        from connection: AVCaptureConnection
    ) {
        // 在 workQueue 上串行访问 busy / lastFrameTime，避免上一帧还在识别时排队堆积
        guard !busy else { return }
        let now = Date()
        guard now.timeIntervalSince(lastFrameTime) >= interval else { return }
        guard let pixelBuffer = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        lastFrameTime = now
        busy = true

        let ciImage = CIImage(cvPixelBuffer: pixelBuffer)
        guard let cgImage = ciContext.createCGImage(ciImage, from: ciImage.extent) else {
            busy = false
            return
        }
        let frame = UIImage(cgImage: cgImage)
        let trackedRegions = regions
        let trackedCatalog = catalog

        VisionRecognizer.recognize(image: frame, regions: trackedRegions, catalog: trackedCatalog) { [weak self] raw in
            guard let self = self else { return }
            self.trackQueue.async {
                let stable = self.tracker.ingest(raw)
                let progress = self.tracker.progress(for: raw)
                let changed = stable.frameSignature != self.lastEmittedSignature
                if changed { self.lastEmittedSignature = stable.frameSignature }
                self.workQueue.async { self.busy = false }
                DispatchQueue.main.async {
                    self.onProgress?(progress)
                    if changed && !stable.isEmpty {
                        self.onResult?(stable)
                    }
                }
            }
        }
    }
}
