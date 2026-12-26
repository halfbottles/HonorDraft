# HonorDraft · 王者 BP 自动识别与英雄推荐

面向 iPad mini 4（iPadOS 15.1 + TrollStore）的**场外 BP 决策辅助 App**。摄像头自动扫描另一台设备的 BP 画面，本地识别禁用与双方已选英雄，按可解释的加权模型实时推荐英雄。

## 合规边界（必读）

| 允许 | 禁止 |
|---|---|
| 摄像头/相册采集**另一台设备**的画面 | 读取游戏进程内存、注入 Hook、抓包改协议 |
| 本机摄像头/相册 + 头像图像识别 | 模拟点击、自动选人、代操作游戏 |
| 输出推荐理由，由玩家本人点选 | 透视、技能 CD、野怪刷新等非公开信息 |
| 个人自用、离线运行 | 对外发布、售卖、以「外挂/脚本」名义传播 |

依据：腾讯《王者荣耀》用户协议 6.4、2026-10-15《进一步加强外挂及"演员"违规行为打击力度的公示公告》；司法层面参照 2025 年江西余江「AI 视觉外挂」案——**不读内存不等于免责，是否形成自动化操作链条才是分界**。本 App 链路止于「建议」，不接执行。

## 识别链路

真实 BP 界面里的英雄只以圆形头像呈现、没有英雄名字，因此文字 OCR 不构成有效识别；v0.1.5 起改为**本机头像模板匹配**。

1. `CameraScanner` 每 1.6 秒取一帧（AVFoundation，`.medium` 预设）。
2. `HeroAvatarMatcher` 将帧缩放到宽 ≤640，做 Canny 边缘检测 + 霍夫圆累加器（半径 9–22，投票阈值 7）找出圆形头像候选。
3. 对每个候选做中心/半径自适应精修（±3px / ±2px，仅在首轮得分 <0.75 时触发），取圆内 0.88R 区域缩放到 64×64 圆形掩码。
4. 与 `Resources/avatars/` 中 134 位英雄官方头像的特征比对：HSV 24×16 直方图相关性 0.45 + 4×4 空间 Lab 网格 0.35 + 32×32 低频 Lab 像素相关性 0.20；通过亮度标准差 ≥30、总分 ≥0.55、Top1−Top2 间隔 ≥0.08 三重过滤。
5. 按归一化坐标划入「中央禁用 / 左侧己方 / 右侧敌方」可校准区域，去重排序后连续两帧一致才提交，写入 `DraftState` 并刷新推荐。
6. 文字 OCR 与手动点选保留为兜底入口。

PC 侧原型见 `tools/avatar_match.py` 与 `tools/eval_bp.py`：在 4 张真实 BP 截图（3 张禁用阶段共 25 个圆头像）上达到 **检测召回 100%、精确率 100%、Top1 准确率 100%**，并在 JPEG 压缩、模糊、亮度变化、缩放扰动下保持 96–100%。

## 推荐模型（满分 100）

以**玩家选定的目标分路**为唯一分析视角，不做全队补位分析；候选池再加一道**熟练度准入**——只从玩家标记熟练的英雄中产生备选，避免推荐实际不会玩的英雄。

| 维度 | 权重 | 规则 |
|---|---|---|
| 目标分路准入 | 32 | 选定目标分路后，不能打该分路的英雄直接剔除；适配该分路即得准入分 32 |
| 熟练池准入 | 6 | 仅用户标记 ★ 熟练的英雄进入备选池，得准入分 6 |
| 版本强度 | 24 | T0/T1/T2 = 16/11/6；胜率 50%→55% 线性映射 0–8 |
| 阵容协同 | 22 | 显式 synergy 每个 +5（上限 10）；补足己方缺失关键功能标签每个 +3（上限 12） |
| 对位克制 | 16 | 只统计目标分路上的敌方：counters 命中每个 +5（上限 10）；反制回复 +3、反制突进 +3 |

硬过滤：已 Ban、双方已选、不适配目标分路、未标记熟练的英雄直接剔除。候选集 = 适配目标分路 ∩ 熟练池，实际备选数由熟练池决定（通常 2–5 位）。每条推荐附分项得分与文字理由。

## 目录结构

```
HonorDraft/
├── data/heroes.json                      # 英雄库（权威数据源，134 位英雄 / 20 个功能标签 / 397 协同边 + 385 克制边）
├── app/
│   ├── project.yml                       # XcodeGen 工程描述（iOS 15.1）
│   └── HonorDraft/
│       ├── HonorDraftApp.swift           # 入口
│       ├── Models.swift                  # 数据模型 + 归一化区域
│       ├── HeroCatalog.swift             # 从 App bundle 加载 heroes.json
│       ├── Recommender.swift             # 加权评分引擎
│       ├── HeroAvatarMatcher.swift       # Canny+霍夫圆 + 134 英雄头像特征匹配
│       ├── VisionRecognizer.swift        # 识别调度（头像优先，OCR 兜底）
│       ├── CameraScanner.swift           # 自动取帧 + 连续帧去抖
│       ├── ScanView.swift                # 取景预览 / 区域校准 / 相册识别
│       ├── ContentView.swift             # iPad 双栏主界面
│       ├── Resources/heroes.json         # 随 IPA 打包的数据副本（CI 自动同步）
│       ├── Resources/avatars/            # 134 位英雄官方头像模板（646 KB）
│       ├── Info.plist                    # 含相机、相册权限声明
│       └── HonorDraft.entitlements       # ldid 假签权限
├── assets/avatars/                       # 头像源图（100–200px，与 avatar_index.json 对应）
├── .github/workflows/build.yml           # GitHub Actions 云端编译 + ldid 假签 + IPA 产物
└── tools/
    ├── avatar_match.py                   # PC 侧头像检测与特征匹配原型
    ├── eval_bp.py                        # 4 张真实 BP 截图识别率评测
    ├── bp_eval_groundtruth.json          # 截图真值标注
    ├── bp_eval_circles.json              # 25 个真值圆心与英雄名
    ├── verify_recommender.py             # 推荐引擎参考实现与 BP 场景测试
    └── verify_ocr_matching.py            # OCR 文本清洗与容错匹配测试
```

## 构建与安装（Windows 无 Mac）

1. 在本机运行验证：`python tools/verify_recommender.py` 与 `python tools/verify_ocr_matching.py`。
2. 把整个 `HonorDraft` 目录推到 GitHub 仓库的 `main` 分支。
3. GitHub Actions 自动触发（或手动 Run workflow）：`macos-15` → `brew install xcodegen ldid` → `xcodegen generate` → `xcodebuild CODE_SIGNING_ALLOWED=NO` → `ldid -S` 假签 → 产出 `HonorDraft.ipa`。
4. 下载 Artifact 中的 `HonorDraft.ipa`，用「文件」App 分享给 iPad 上的 **TrollStore** 永久安装。
5. 首次打开允许相机权限，点「自动扫描」，按实际 BP 画面用「校准区域」微调三个框一次（保存到本机 UserDefaults）。

## 已知限制与后续

- **适用界面**：当前识别针对「禁用阶段」中央上下两排圆形头像（真实 BP 截图验证 25/25）；英雄池网格用的是皮肤海报，非头像图标，不作为识别输入。顶部两队小圆为玩家资料头像，不参与识别。
- **真机校准**：`ScanRegions` 默认值已按真实禁用界面布局预设，若分辨率或比例不同可通过校准滑块微调红/蓝/橙三框。
- **A8 性能**：霍夫检测在宽 ≤640 的灰度图上进行，特征匹配 134 模板，纯 CPU；若掉帧可增大 `CameraScanner(interval:)`。
- **数据维护**：版本更新后只需改 `data/heroes.json`，CI 会自动同步进 IPA，无需改 Swift 代码。
