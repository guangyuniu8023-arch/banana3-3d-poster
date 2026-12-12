# 商业视觉排版、5 维文案与 3D 空间层级规范

## 1. 卖点驱动的 5 维规划框架

在构造 `--config-json` 前，先观察原图的主体品类（人像穿搭、美妆香氛、运动球鞋、3C 数码、腕表配饰、生活方式静物等）、材质高光、剪影轮廓与留白区域，一次性敲定以下 5 个维度：

### 维度一：文案内容（提炼真实卖点，拒绝空洞套话）
- 从画面可见的材质、结构、光影、廓形或使用场景提炼文案（例如钛金属光泽、真丝垂坠、气垫缓震、冷萃香气、暗夜柔焦），不使用无意义的占位词。
- **默认语种与调性**：采用克制、高级的**中英混排**（英文大标题/微型技术标签 + 中文核心卖点与有力收尾标语）。用户指定纯中文、纯英文或特定品牌活动文案时，严格按用户指定语种与字句执行。
- **事实边界**：用户未给出真实品牌名、人名或价格参数时，使用贴合画面气质的中性商业表达，不编造真实个人姓名、未经要求的水印、二维码或虚假促销价格。

### 维度二：字体风格配对（离线商业字库）
- 每个海报控制在 **2～3 套互补字族**（大标题 Display + 卖点正文 Spec/Chinese + 微型参数 Mono），直接通过 `font_style` 预设或 `fonts` 字段选用，映射关系见 [内置开源字体目录](font-catalog.md)：
  - **高奢杂志 / 时装人像**：`"editorial"`（Playfair Display + Noto Serif SC）或 `"luxury"`（Cormorant Garamond + Noto Serif SC）
  - **香氛美妆 / 珠宝腕表**：`"beauty"`（Cinzel + Noto Serif SC）
  - **先锋潮牌 / 太阳镜 / 街头穿搭**：`"streetwear"`（Syne + Space Grotesk + Noto Sans SC Black）
  - **运动球鞋 / 户外机能 / 汽车**：`"athletic"`（Bebas Neue + Oswald + Noto Sans SC Black）
  - **硬核工业 / 机械器材**：`"industrial"`（Oswald + Space Grotesk + Noto Sans SC）
  - **3C 数码 / 耳机音频 / 电竞硬件**：`"tech3c"`（Orbitron + Inter + IBM Plex Mono + Noto Sans SC）
  - **极简数码 / 家居美学**：`"minimal"`（Inter ExtraBold + Inter + Noto Sans SC）
  - **东方美学 / 茶饮器物 / 新中式**：`"guochao"`（Cinzel + ZCOOL XiaoWei）

### 维度三：竖屏版式几何与可读性优先的穿插遮挡
- **默认竖屏（`1080×1920`）优先**：
  - 默认 `canvas_mode: "vertical"` 在 `1080×1920` 舞台中央建立 `920px` 宽的圆角 3D 悬浮海报卡，天然避开手机端顶部状态栏、右侧互动图标与底部信息遮挡区。
  - 若使用 `"fullbleed"` 满屏模式，脚本会自动加大安全边距（左右 `56px`、顶部 `118px`、底部 `168px`），文案块不宜超过 2 组，保持通透呼吸感。
- **可读性第一的夹心遮挡（Readability-First Occlusion）**：
  - 后置大标题 `headline` 放在主体头顶、肩颈上方或环形镂空（如头戴式耳机头梁、提手）区域，让主体前缘遮挡字母下沿约 **15%～35%**，既能一眼看清完整单词/汉字，又能立即建立“字在主体背后”的真实空间穿插感。
  - 避免把 `headline` 的 `top_ratio` 设在人脸正中或把文字切成无法辨认的碎块；省略 `top_ratio` 时，脚本会根据抠图主体的真实顶部坐标自动计算最佳穿插高度。
- **主标题左右拆分技巧**：
  - 将 `headline` 拆为语义或视觉均衡的 `left` 与 `right`（如 `{"left": "VO", "right": "GUE"}`、`{"left": "AIR", "right": " MAX"}`、`{"left": "超感", "right": "钛金"}`），配合 `bilateral` 或 `counter_stack` 进场时最具张力。

### 维度四：色彩采样与舞台主题和谐
- **舞台主题匹配**：
  - 暗调照片、夜景、霓虹、深色棚拍、金属科技感商品 → 选 `stage_theme: "dark"`；
  - 浅色背景静物、白底电商图、极简护肤品、银白数码产品、明亮日系写真 → 选 `stage_theme: "apple-gray"`。
- **高光强调色 `accent_color`**：可省略交由脚本自动从主体高光区采样，也可指定与画面主色调呼应的 `#RRGGBB`（如香槟金 `#E5C185`、冰川蓝 `#7DD3FC`、绯红 `#FB7185`、荧光青 `#34D399`），使前景标签像处于同一摄影棚光源下。

### 维度五：Z 轴空间分层与品类动效匹配
- **前后双层夹心结构**：
  - `plate-text-back`（后置文字板）：默认插在主主体层正后方（`L1` 背景之前、主主体 `L2/LN` 之后），并投射跟随镜头视差偏移的主体柔和阴影（`castShadow`），强化前后物理距离。
  - `plate-front`（前置信息板）：悬浮在最前景（`norm = 1.18`），承载精炼的卖点参数块 `front_blocks`、顶部角标与底部品牌主标语。画面极其干净极简时，可只设 `bottom_left` / `bottom_right` 而将 `front_blocks` 留空，把视觉中心让给主体与后置大标题。
- **进场与运镜风格配对（拒绝千篇一律）**：
  - `entry_style: "editorial_mask"` + `motion_style: "subtle"`（或 `"showcase"`）：垂直遮罩升起，适合高奢杂志封面、人像写真、美妆香氛；
  - `entry_style: "bilateral"` + `motion_style: "showcase"`：左右高速对撞聚拢 + 第三幕多层玻璃 3D 侧转展开，适合潮牌、眼镜、街头穿搭；
  - `entry_style: "counter_stack"` + `motion_style: "showcase"`：错位水平精密滑入，适合 3C 耳机、相机、腕表、精密硬件；
  - `entry_style: "zero_g_scale"` + `levitate_hero: true` + `motion_style: "showcase"`：反重力锁焦进场 + 主体微悬浮呼吸，适合悬浮球鞋、腾空数码单品。

---

## 2. 三档 3D 立体景深预设

| 档位 (`depth_intensity`) | 视差位移幅度 | 反向推拉 (Dolly-Zoom) | 主体动态投影偏移 | 第三幕侧转角与 Z 轴展开跨度 | `L1` 光学景深柔化 | 推荐场景 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`"low"`（低）** | `±18 px` | 轻柔 (`+0.03` / `+0.04`) | `±9 px` | `-16°` / `130 px` | `0.6 px` | 高奢珠宝、腕表、清冷人像、极简杂志封面 |
| **`"medium"`（中 · 默认）** | `±28 px` | 均衡 (`-0.04` / `+0.07`) | `±16 px` | `-24°` / `225 px` | `1.1 px` | 绝大多数电商大片、品牌海报、穿搭与数码主图 |
| **`"high"`（高）** | `±44 px` | 戏剧感 (`-0.08` / `+0.12`) | `±26 px` | `-31°` / `320 px` | `1.7 px` | 球鞋发售、街头潮牌、高冲击力展示短片 |
