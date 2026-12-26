import Foundation
import UIKit
import Vision

/// 纯本地头像识别：Canny + 霍夫圆检测 → 圆形头像裁切 → 134 位英雄官方头像模板特征匹配。
/// 真实 BP 画面只有英雄头像、没有英雄名，因此文字 OCR 无法识别；本模块改用图像特征。
/// 仅做本地视觉计算，不读取游戏内存、不注入、不发送任何控制指令。
enum HeroAvatarMatcher {

    // MARK: - 64x64 BGRA 像素缓冲

    struct RGBAImage {
        let width: Int
        let height: Int
        var bytes: [UInt8]  // 小端 BGRA

        static func from(cgImage: CGImage, maxWidth: Int = 640) -> RGBAImage? {
            let ow = cgImage.width
            let oh = cgImage.height
            let scale = min(1.0, Double(maxWidth) / Double(max(1, ow)))
            let w = max(1, Int(round(Double(ow) * scale)))
            let h = max(1, Int(round(Double(oh) * scale)))
            var bytes = [UInt8](repeating: 0, count: w * h * 4)
            let cs = CGColorSpaceCreateDeviceRGB()
            let ok = bytes.withUnsafeMutableBytes { raw -> Bool in
                guard let ctx = CGContext(
                    data: raw.baseAddress, width: w, height: h,
                    bitsPerComponent: 8, bytesPerRow: w * 4, space: cs,
                    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue | CGBitmapInfo.byteOrder32Little.rawValue
                ) else { return false }
                ctx.interpolationQuality = .high
                ctx.draw(cgImage, in: CGRect(x: 0, y: 0, width: w, height: h))
                return true
            }
            return ok ? RGBAImage(width: w, height: h, bytes: bytes) : nil
        }

        /// 以 (cx, cy) 为圆心、半径 r*ratio 的方形区域缩放到 size×size（坐标基于本图像空间）
        func cropAvatar(cx: Double, cy: Double, r: Double, ratio: Double = 0.88, size: Int = 64) -> RGBAImage? {
            let half = r * ratio
            let side = half * 2
            guard side > 4 else { return nil }
            let x0 = cx - half
            let y0 = cy - half
            var out = [UInt8](repeating: 0, count: size * size * 4)
            for py in 0..<size {
                let sy = y0 + (Double(py) + 0.5) / Double(size) * side
                let iy = Int(sy.rounded())
                if iy < 0 || iy >= height { continue }
                for px in 0..<size {
                    let sx = x0 + (Double(px) + 0.5) / Double(size) * side
                    let ix = Int(sx.rounded())
                    if ix < 0 || ix >= width { continue }
                    let si = (iy * width + ix) * 4
                    let di = (py * size + px) * 4
                    out[di] = bytes[si]
                    out[di + 1] = bytes[si + 1]
                    out[di + 2] = bytes[si + 2]
                    out[di + 3] = 255
                }
            }
            return RGBAImage(width: size, height: size, bytes: out)
        }
    }

    // MARK: - 特征定义

    private struct AvatarFeature {
        var grid = [Float](repeating: 0, count: 48)    // 4x4 Lab 均值
        var hist = [Float](repeating: 0, count: 384)   // HSV 24x16 直方图
        var low = [Float](repeating: 0, count: 32 * 32) // 低频 Lab 向量
    }

    private struct Template {
        let id: String
        let name: String
        let feature: AvatarFeature
    }

    private struct Match {
        let id: String
        let name: String
        let score: Float
        let margin: Float
    }

    private static let size = 64
    private static let lowSize = 32
    private static let discMask: [Bool] = {
        var m = [Bool](repeating: false, count: size * size)
        let c = Double(size) / 2
        let lim = c * 0.96
        for y in 0..<size {
            for x in 0..<size {
                let dx = Double(x) + 0.5 - c
                let dy = Double(y) + 0.5 - c
                m[y * size + x] = dx * dx + dy * dy <= lim * lim
            }
        }
        return m
    }()
    private static let lowDiscIndices: [Int] = {
        var idx: [Int] = []
        let c = Double(lowSize) / 2
        let lim = c * 0.96
        for y in 0..<lowSize {
            for x in 0..<lowSize {
                let dx = Double(x) + 0.5 - c
                let dy = Double(y) + 0.5 - c
                if dx * dx + dy * dy <= lim * lim { idx.append(y * lowSize + x) }
            }
        }
        return idx
    }()
    private static let gridCounts: [Float] = {
        var c = [Float](repeating: 0, count: 16)
        for y in 0..<size {
            for x in 0..<size where discMask[y * size + x] {
                c[(y / 16) * 4 + (x / 16)] += 1
            }
        }
        return c
    }()

    private static var templates: [Template] = []
    private static let loadLock = NSLock()
    private static let workQueue = DispatchQueue(label: "com.honordraft.avatar", qos: .userInitiated)

    // MARK: - 颜色转换（与 OpenCV BGR2LAB / BGR2HSV 对齐）

    private static func bgrToLab(b: UInt8, g: UInt8, r: UInt8) -> (Float, Float, Float) {
        let rf = Float(r) / 255, gf = Float(g) / 255, bf = Float(b) / 255
        let rl = rf <= 0.04045 ? rf / 12.92 : pow((rf + 0.055) / 1.055, 2.4)
        let gl = gf <= 0.04045 ? gf / 12.92 : pow((gf + 0.055) / 1.055, 2.4)
        let bl = bf <= 0.04045 ? bf / 12.92 : pow((bf + 0.055) / 1.055, 2.4)
        let X = rl * 0.4124564 + gl * 0.3575761 + bl * 0.1804375
        let Y = rl * 0.2126729 + gl * 0.7151522 + bl * 0.0721750
        let Z = rl * 0.0193339 + gl * 0.1191920 + bl * 0.9503041
        func f(_ t: Float) -> Float { t > 0.008856 ? cbrt(t) : 7.787 * t + 16.0 / 116.0 }
        let fx = f(X / 0.95047), fy = f(Y), fz = f(Z / 1.08883)
        return (116 * fy - 16, 500 * (fx - fy) + 128, 200 * (fy - fz) + 128)
    }

    private static func bgrToHsvBin(b: UInt8, g: UInt8, r: UInt8) -> (Int, Int) {
        let rf = Float(r) / 255, gf = Float(g) / 255, bf = Float(b) / 255
        let mx = max(rf, max(gf, bf))
        let mn = min(rf, min(gf, bf))
        let delta = mx - mn
        var h: Float = 0
        if delta > 0 {
            if mx == rf { h = 60 * ((gf - bf) / delta) }
            else if mx == gf { h = 60 * ((bf - rf) / delta + 2) }
            else { h = 60 * ((rf - gf) / delta + 4) }
            if h < 0 { h += 360 }
        }
        let hBin = min(23, Int(h / 7.5))          // OpenCV H 0..179 → 24 bins
        let sVal = mx > 0 ? delta / mx * 255 : 0
        let sBin = min(15, Int(sVal / 16))        // S 0..255 → 16 bins
        return (hBin, sBin)
    }

    // MARK: - 特征提取

    private static func feature(of img: RGBAImage) -> AvatarFeature {
        var f = AvatarFeature()
        var labL = [Float](repeating: 0, count: size * size)
        var labA = [Float](repeating: 0, count: size * size)
        var labB = [Float](repeating: 0, count: size * size)
        var total: Float = 0

        for y in 0..<size {
            for x in 0..<size {
                let p = y * size + x
                if !discMask[p] { continue }
                let i = p * 4
                let (L, a, bb) = bgrToLab(b: img.bytes[i], g: img.bytes[i + 1], r: img.bytes[i + 2])
                labL[p] = L; labA[p] = a; labB[p] = bb
                let cell = (y / 16) * 4 + (x / 16)
                f.grid[cell * 3] += L
                f.grid[cell * 3 + 1] += a
                f.grid[cell * 3 + 2] += bb
                let (hb, sb) = bgrToHsvBin(b: img.bytes[i], g: img.bytes[i + 1], r: img.bytes[i + 2])
                f.hist[hb * 16 + sb] += 1
                total += 1
            }
        }
        for c in 0..<16 where gridCounts[c] > 0 {
            for k in 0..<3 { f.grid[c * 3 + k] /= gridCounts[c] }
        }
        if total > 0 {
            for i in 0..<384 { f.hist[i] /= total }
        }

        // 低频 Lab：高斯模糊 σ=2.2 → 2x2 降采样到 32x32 → 圆形掩码内均值方差归一化
        let blurL = gaussianBlur(labL, sigma: 2.2)
        let blurA = gaussianBlur(labA, sigma: 2.2)
        let blurB = gaussianBlur(labB, sigma: 2.2)
        var lowLab = [Float](repeating: 0, count: lowSize * lowSize * 3)
        for y in 0..<lowSize {
            for x in 0..<lowSize {
                let p = (y * 2) * size + (x * 2)
                let q = (y * lowSize + x) * 3
                lowLab[q] = (blurL[p] + blurL[p + 1] + blurL[p + size] + blurL[p + size + 1]) * 0.25
                lowLab[q + 1] = (blurA[p] + blurA[p + 1] + blurA[p + size] + blurA[p + size + 1]) * 0.25
                lowLab[q + 2] = (blurB[p] + blurB[p + 1] + blurB[p + size] + blurB[p + size + 1]) * 0.25
            }
        }
        let idx = lowDiscIndices
        var mean: Float = 0
        for k in 0..<idx.count { mean += lowLab[idx[k] * 3] + lowLab[idx[k] * 3 + 1] + lowLab[idx[k] * 3 + 2] }
        mean /= Float(idx.count) * 3
        var variance: Float = 0
        for k in 0..<idx.count {
            let q = idx[k] * 3
            for c in 0..<3 { let d = lowLab[q + c] - mean; variance += d * d }
        }
        let std = sqrt(variance / (Float(idx.count) * 3)) + 1e-5
        for k in 0..<idx.count {
            let q = idx[k] * 3
            f.low[idx[k]] = (lowLab[q] + lowLab[q + 1] + lowLab[q + 2] - 3 * mean) / (3 * std)
        }
        return f
    }

    private static func gaussianBlur(_ src: [Float], sigma: Float) -> [Float] {
        let radius = Int(ceil(3 * sigma))
        var kernel = [Float](repeating: 0, count: radius * 2 + 1)
        var sum: Float = 0
        for i in -radius...radius {
            let v = exp(-Float(i * i) / (2 * sigma * sigma))
            kernel[i + radius] = v
            sum += v
        }
        for i in 0..<kernel.count { kernel[i] /= sum }
        var tmp = [Float](repeating: 0, count: src.count)
        var dst = [Float](repeating: 0, count: src.count)
        for y in 0..<size {
            for x in 0..<size {
                var acc: Float = 0
                for k in -radius...radius {
                    let xx = min(size - 1, max(0, x + k))
                    acc += src[y * size + xx] * kernel[k + radius]
                }
                tmp[y * size + x] = acc
            }
        }
        for y in 0..<size {
            for x in 0..<size {
                var acc: Float = 0
                for k in -radius...radius {
                    let yy = min(size - 1, max(0, y + k))
                    acc += tmp[yy * size + x] * kernel[k + radius]
                }
                dst[y * size + x] = acc
            }
        }
        return dst
    }

    /// 圆内（头像圆盘）的 Lab 三通道标准差：L 为 0..100 量纲，a/b 与 OpenCV 8bit Lab 同量纲。
    /// 空禁用位（只有「禁止」占位图标）三个通道方差都低；模糊/失焦的真实头像 L 方差可降到 8 左右，
    /// 但 a/b 方差仍明显高于空位，所以识别时用「L 方差下限 + a/b 方差不能同时过低」两条一起挡。
    private static func stats(of img: RGBAImage) -> (luma: Float, a: Float, b: Float) {
        var sL: Float = 0, sL2: Float = 0, sA: Float = 0, sA2: Float = 0, sB: Float = 0, sB2: Float = 0
        var n: Float = 0
        for y in 0..<size {
            for x in 0..<size where discMask[y * size + x] {
                let i = (y * size + x) * 4
                let (L, a, b) = bgrToLab(b: img.bytes[i], g: img.bytes[i + 1], r: img.bytes[i + 2])
                sL += L; sL2 += L * L
                sA += a; sA2 += a * a
                sB += b; sB2 += b * b
                n += 1
            }
        }
        guard n > 0 else { return (0, 0, 0) }
        return (sqrt(max(0, sL2 / n - (sL / n) * (sL / n))),
                sqrt(max(0, sA2 / n - (sA / n) * (sA / n))),
                sqrt(max(0, sB2 / n - (sB / n) * (sB / n))))
    }

    private static func isBlankSlot(_ st: (luma: Float, a: Float, b: Float)) -> Bool {
        // 实测：空禁用位 luma≈7.4、a≈2、b≈1（本函数量纲）；失焦头像 luma≥8、a/b 至少一个 ≥3.5
        if st.luma < 8.5 { return true }
        return st.a < 3.0 && st.b < 3.0
    }

    private static func similarity(_ a: AvatarFeature, _ b: AvatarFeature) -> Float {
        var ma: Float = 0, mb: Float = 0
        for i in 0..<384 { ma += a.hist[i]; mb += b.hist[i] }
        ma /= 384; mb /= 384
        var cov: Float = 0, va: Float = 0, vb: Float = 0
        for i in 0..<384 {
            let da = a.hist[i] - ma, db = b.hist[i] - mb
            cov += da * db; va += da * da; vb += db * db
        }
        let histCorr = va > 1e-9 && vb > 1e-9 ? cov / (sqrt(va) * sqrt(vb)) : 0
        var gs: Float = 0
        for i in 0..<48 { let d = a.grid[i] - b.grid[i]; gs += d * d }
        let gridSim = max(-1, min(1, 1 - sqrt(gs / 48) / 42))
        var pc: Float = 0
        let n = lowDiscIndices.count
        for i in 0..<n { pc += a.low[lowDiscIndices[i]] * b.low[lowDiscIndices[i]] }
        pc /= Float(n)
        return 0.45 * histCorr + 0.35 * gridSim + 0.20 * pc
    }

    private static func match(_ crop: RGBAImage) -> Match? {
        // 空禁用位 / 文字区过滤（亮度方差 + 色度方差，替代原来单一 11.8 的亮度阈值以兼顾失焦帧召回）
        let st = stats(of: crop)
        if isBlankSlot(st) { return nil }
        let f = feature(of: crop)
        var best: Match?
        var second: Float = -2
        for t in templates {
            let s = similarity(f, t.feature)
            if best == nil || s > best!.score {
                if let b = best { second = b.score }
                best = Match(id: t.id, name: t.name, score: s, margin: s - second)
            } else if s > second {
                second = s
            }
        }
        // Lab L 采用 0..100 量纲（与 Python OpenCV 0..255 不同），故 margin 阈值相应收紧到 0.02
        guard let m = best, m.score >= 0.55, m.score - second >= 0.02 else { return nil }
        return Match(id: m.id, name: m.name, score: m.score, margin: m.score - second)
    }

    // MARK: - 模板加载

    private static func ensureTemplates(catalog: HeroCatalog) {
        loadLock.lock()
        defer { loadLock.unlock() }
        if !templates.isEmpty { return }
        guard let dir = Bundle.main.resourceURL?.appendingPathComponent("avatars", isDirectory: true) else { return }
        var loaded: [Template] = []
        for hero in catalog.heroes {
            let path = dir.appendingPathComponent(hero.id + ".jpg").path
            guard let ui = UIImage(contentsOfFile: path),
                  let cg = ui.cgImage,
                  let img = RGBAImage.from(cgImage: cg, maxWidth: 64) else { continue }
            loaded.append(Template(id: hero.id, name: hero.name, feature: feature(of: img)))
        }
        templates = loaded
    }

    // MARK: - Canny + 霍夫圆检测（低分辨率加速）

    private static func grayAndBlur(_ img: RGBAImage, applyBlur: Bool) -> [Float] {
        let n = img.width * img.height
        var g = [Float](repeating: 0, count: n)
        for i in 0..<n {
            let p = i * 4
            g[i] = 0.114 * Float(img.bytes[p]) + 0.587 * Float(img.bytes[p + 1]) + 0.299 * Float(img.bytes[p + 2])
        }
        guard applyBlur else { return g }
        // 3x3 均值模糊近似中值滤波
        var out = [Float](repeating: 0, count: n)
        let w = img.width, h = img.height
        for y in 1..<(h - 1) {
            for x in 1..<(w - 1) {
                var s: Float = 0
                for dy in -1...1 {
                    for dx in -1...1 { s += g[(y + dy) * w + (x + dx)] }
                }
                out[y * w + x] = s / 9
            }
        }
        return out
    }

    private static func canny(_ gray: [Float], width w: Int, height h: Int, low: Float, high: Float)
        -> (edges: [UInt8], angles: [Float]) {
        var mag = [Float](repeating: 0, count: w * h)
        var ang = [Float](repeating: 0, count: w * h)
        for y in 1..<(h - 1) {
            for x in 1..<(w - 1) {
                let p = y * w + x
                let tl = gray[p - w - 1], tc = gray[p - w], tr = gray[p - w + 1]
                let ml = gray[p - 1], mr = gray[p + 1]
                let bl = gray[p + w - 1], bc = gray[p + w], br = gray[p + w + 1]
                let gx = -tl - 2 * ml - bl + tr + 2 * mr + br
                let gy = -tl - 2 * tc - tr + bl + 2 * bc + br
                mag[p] = sqrt(gx * gx + gy * gy)
                ang[p] = atan2(gy, gx)
            }
        }
        var strong = [Bool](repeating: false, count: w * h)
        var weak = [Bool](repeating: false, count: w * h)
        for y in 1..<(h - 1) {
            for x in 1..<(w - 1) {
                let p = y * w + x
                let m = mag[p]
                if m < low { continue }
                let q = Int(round(ang[p] / (Float.pi / 4))) % 4
                var n1: Float = 0, n2: Float = 0
                switch q {
                case 0: n1 = mag[p - w]; n2 = mag[p + w]
                case 1: n1 = mag[p - w + 1]; n2 = mag[p + w - 1]
                case 2: n1 = mag[p + 1]; n2 = mag[p - 1]
                default: n1 = mag[p - w - 1]; n2 = mag[p + w + 1]
                }
                if m < n1 || m < n2 { continue }
                if m >= high { strong[p] = true } else { weak[p] = true }
            }
        }
        var edges = [UInt8](repeating: 0, count: w * h)
        var queue = [Int]()
        for p in 0..<(w * h) where strong[p] {
            edges[p] = 1
            queue.append(p)
        }
        var head = 0
        while head < queue.count {
            let p = queue[head]; head += 1
            let y = p / w, x = p % w
            for dy in -1...1 {
                let ny = y + dy
                if ny < 0 || ny >= h { continue }
                for dx in -1...1 {
                    let nx = x + dx
                    if nx < 0 || nx >= w { continue }
                    let q = ny * w + nx
                    if weak[q] && edges[q] == 0 {
                        edges[q] = 1
                        queue.append(q)
                    }
                }
            }
        }
        return (edges, ang)
    }

    /// 双尺度（原图 / 3x3 模糊）霍夫候选合并：兼顾不同截图分辨率与边缘对比度。
    private static func detectCandidates(in img: RGBAImage, regions: ScanRegions) -> [(x: Double, y: Double, r: Double)] {
        let raw = detectCandidatesOnce(in: img, applyBlur: false, regions: regions)
        let blurred = detectCandidatesOnce(in: img, applyBlur: true, regions: regions)
        var out = [(x: Double, y: Double, r: Double)]()
        for c in raw + blurred {
            let lim = max(10.0, 0.9 * c.r)
            if out.contains(where: { (c.x - $0.x) * (c.x - $0.x) + (c.y - $0.y) * (c.y - $0.y) < lim * lim }) {
                continue
            }
            out.append(c)
        }
        return out
    }

    private static func detectCandidatesOnce(in img: RGBAImage, applyBlur: Bool, regions: ScanRegions)
        -> [(x: Double, y: Double, r: Double)] {
        let w = img.width, h = img.height
        let gray = grayAndBlur(img, applyBlur: applyBlur)
        let can = canny(gray, width: w, height: h, low: 15, high: 30)
        var edgeIdx = [Int]()
        var edgeAng = [Float]()
        for p in 0..<(w * h) where can.edges[p] > 0 {
            edgeIdx.append(p)
            edgeAng.append(can.angles[p])
        }
        guard !edgeIdx.isEmpty else { return [] }

        // 半径按图像短边自适应（原 PC 侧参数 0.045~0.105），避免固定 9..22 漏掉窄截图的大头像
        let rMin = max(6, Int(Double(min(w, h)) * 0.045))
        let rMax = max(rMin + 1, Int(Double(min(w, h)) * 0.105))
        struct Peak { let votes: Int; let x: Double; let y: Double; let r: Double }
        var peaks = [Peak]()
        for r in rMin...rMax {
            var acc = [UInt16](repeating: 0, count: w * h)
            for k in 0..<edgeIdx.count {
                let p = edgeIdx[k]
                let ey = Float(p / w), ex = Float(p % w)
                let ca = cos(edgeAng[k]), sa = sin(edgeAng[k])
                for sign: Float in [1, -1] {
                    let px = Int(round(ex + sign * Float(r) * ca))
                    let py = Int(round(ey + sign * Float(r) * sa))
                    if px >= 0 && px < w && py >= 0 && py < h {
                        let q = py * w + px
                        if acc[q] < UInt16.max { acc[q] += 1 }
                    }
                }
            }
            for y in 1..<(h - 1) {
                for x in 1..<(w - 1) {
                    let p = y * w + x
                    let v = acc[p]
                    if v < 5 { continue }
                    if v < acc[p - w - 1] || v < acc[p - w] || v < acc[p - w + 1] ||
                       v < acc[p - 1] || v < acc[p + 1] ||
                       v < acc[p + w - 1] || v < acc[p + w] || v < acc[p + w + 1] { continue }
                    peaks.append(Peak(votes: Int(v), x: Double(x), y: Double(y), r: Double(r)))
                }
            }
        }
        peaks.sort { $0.votes > $1.votes }
        var out = [(x: Double, y: Double, r: Double)]()
        let dw = Double(w), dh = Double(h)
        for p in peaks {
            let ox = p.x, oy = p.y
            // 候选必须落在三个可校准区域之一：禁用区（中央）+ 己方列（左）+ 敌方列（右）。
            // 选人阶段双方已选头像会出现在左右两列，必须把这两列也纳入候选范围。
            let nx = ox / dw, ny = oy / dh
            guard regions.banned.contains(nx, ny) || regions.ally.contains(nx, ny) || regions.enemy.contains(nx, ny) else { continue }
            let lim = max(10.0, 0.9 * p.r)
            if out.contains(where: { (ox - $0.x) * (ox - $0.x) + (oy - $0.y) * (oy - $0.y) < lim * lim }) {
                continue
            }
            out.append((ox, oy, p.r))
            if out.count >= 18 { break }  // 限制候选数，控制 A8 上特征匹配耗时
        }
        return out
    }

    // MARK: - 主入口

    static func recognize(
        image: UIImage,
        regions: ScanRegions,
        catalog: HeroCatalog,
        completion: @escaping (ScanResult) -> Void
    ) {
        guard let cgImage = image.cgImage else { completion(ScanResult()); return }
        workQueue.async {
            ensureTemplates(catalog: catalog)
            guard !templates.isEmpty,
                  let img = RGBAImage.from(cgImage: cgImage, maxWidth: 640) else {
                completion(ScanResult())
                return
            }
            let candidates = detectCandidates(in: img, regions: regions)
            struct Loc { var x: Double; var y: Double; var best: Match }
            var locs: [Loc] = []

            func eval(_ cx: Double, _ cy: Double, _ r: Double) -> Match? {
                guard let crop = img.cropAvatar(cx: cx, cy: cy, r: r, ratio: 0.84) else { return nil }
                return match(crop)
            }

            for c in candidates {
                var best = eval(c.x, c.y, c.r)
                if best == nil || best!.score < 0.75 {
                    for dy in [-3.0, 0.0, 3.0] {
                        for dx in [-3.0, 0.0, 3.0] {
                            for dr in [-2.0, 0.0, 2.0] {
                                if let m = eval(c.x + dx, c.y + dy, c.r + dr),
                                   (best == nil || m.score > best!.score) {
                                    best = m
                                }
                            }
                        }
                    }
                }
                guard let m = best else { continue }
                if let idx = locs.firstIndex(where: {
                    (c.x - $0.x) * (c.x - $0.x) + (c.y - $0.y) * (c.y - $0.y) <= 24 * 24
                }) {
                    if m.score > locs[idx].best.score {
                        locs[idx].best = m
                        locs[idx].x = c.x
                        locs[idx].y = c.y
                    }
                } else {
                    locs.append(Loc(x: c.x, y: c.y, best: m))
                }
            }

            var result = ScanResult()
            let w = Double(img.width), h = Double(img.height)
            for loc in locs {
                let nx = loc.x / w, ny = loc.y / h
                let zone: String?
                if regions.banned.contains(nx, ny) { zone = "banned" }
                else if regions.ally.contains(nx, ny) { zone = "ally" }
                else if regions.enemy.contains(nx, ny) { zone = "enemy" }
                else { zone = nil }
                guard let zone = zone else { continue }
                let obs = ScanObservation(
                    id: loc.best.id, heroId: loc.best.id, name: loc.best.name,
                    confidence: Double(loc.best.score), x: nx, y: ny
                )
                switch zone {
                case "banned":
                    if !result.banned.contains(where: { $0.heroId == obs.heroId }) { result.banned.append(obs) }
                case "ally":
                    if !result.ally.contains(where: { $0.heroId == obs.heroId }) { result.ally.append(obs) }
                default:
                    if !result.enemy.contains(where: { $0.heroId == obs.heroId }) { result.enemy.append(obs) }
                }
            }
            result.banned.sort { $0.x == $1.x ? $0.y < $1.y : $0.x < $1.x }
            result.ally.sort { $0.x == $1.x ? $0.y < $1.y : $0.x < $1.x }
            result.enemy.sort { $0.x == $1.x ? $0.y < $1.y : $0.x < $1.x }
            let b = result.banned.map { $0.heroId }.joined(separator: ",")
            let a = result.ally.map { $0.heroId }.joined(separator: ",")
            let e = result.enemy.map { $0.heroId }.joined(separator: ",")
            result.frameSignature = "B:\(b)|A:\(a)|E:\(e)"
            completion(result)
        }
    }
}
