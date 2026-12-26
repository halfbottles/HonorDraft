import AVFoundation
import Combine
import CoreImage
import CoreMedia
import UIKit

/// 摄像头自动取帧 + Vision 识别调度 + 连续帧去抖
/// 仅采集图像并输出识别文本，不向任何设备发送控制指令
final class CameraScanner: NSObject, ObservableObject, AVCaptureVideoDataOutputSampleBufferDelegate {

    let session = AVCaptureSession()
    private let videoOutput = AVCaptureVideoDataOutput()
    private let workQueue = DispatchQueue(label: "com.honordraft.camera", qos: .userInitiated)
    private let ciContext = CIContext(options: nil)
    private var lastFrameTime = Date.distantPast
    private var lastSignature = ""
    private var stableCount = 0
    private let interval: TimeInterval

    var regions: ScanRegions = .default
    var catalog: HeroCatalog = .shared
    var onResult: ((ScanResult) -> Void)?
    var onStatus: ((String) -> Void)?
    @Published private(set) var isRunning = false

    init(interval: TimeInterval = 1.6) {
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
        workQueue.async { [weak self] in self?.session.startRunning() }
        onStatus?("自动扫描中：每 \(String(format: "%.1f", interval)) 秒识别一帧")
    }

    func stop() {
        guard isRunning else { return }
        isRunning = false
        workQueue.async { [weak self] in self?.session.stopRunning() }
        onStatus?("已暂停扫描")
    }

    func captureOutput(
        _ output: AVCaptureOutput,
        didOutput sampleBuffer: CMSampleBuffer,
        from connection: AVCaptureConnection
    ) {
        let now = Date()
        guard now.timeIntervalSince(lastFrameTime) >= interval else { return }
        lastFrameTime = now

        guard let pixelBuffer = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        let ciImage = CIImage(cvPixelBuffer: pixelBuffer)
        guard let cgImage = ciContext.createCGImage(ciImage, from: ciImage.extent) else { return }
        let frame = UIImage(cgImage: cgImage)

        VisionRecognizer.recognize(image: frame, regions: regions, catalog: catalog) { [weak self] result in
            guard let self = self, !result.isEmpty else { return }
            if result.frameSignature == self.lastSignature {
                self.stableCount += 1
                if self.stableCount >= 2 {
                    DispatchQueue.main.async { self.onResult?(result) }
                }
            } else {
                self.lastSignature = result.frameSignature
                self.stableCount = 1
            }
        }
    }
}
