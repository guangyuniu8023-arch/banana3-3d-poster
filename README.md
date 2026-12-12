# banana3-3d-poster（端内固定脚本适配版）

> **单张照片 / 商品图 → 100% 原像素锁定前景拆层 + 5 维商业文案排版 → 1080×1920 竖屏 60fps 真 3D 空间文字动态海报（MP4）**

专为**只能执行包内固定脚本、不临时写改代码、禁止运行时外网请求**的端内沙箱 Agent 环境改造。

---

## 核心特性

1. **单命令固定脚本驱动（零现场写代码）**：
   - 宿主 Agent 看图构造 JSON，配合现成抠图工具 `subject_cutout` 传入遮罩，只需执行**一条固定命令** `scripts/render.py --out <dir> --config-json '<JSON>'`，即可一次性产出 **60fps H.264 MP4 成片**、**6 帧关键画面质检图**与**零外链离线 HyperFrames 工程包**。
2. **主体 100% 原像素锁定 + 内置多尺度背景修复（方案 A）**：
   - 前景层 `L2..LN` 直接从原图像素与抠图遮罩提取并做边缘去杂色处理，人脸五官与商品材质**零 AI 重绘变形**；
   - 背景层 `L1` 默认由脚本内置多尺度金字塔扩散 + 纹理修复自动抹除主体残影，并叠加 1.20x 视差安全扩边与景深柔化；同时支持可选接入 Seedream 5.0 Pro 背景补全。
3. **默认 1080×1920 竖屏与手机端安全区自适应**：
   - 默认输出 `1080×1920`（9:16 竖屏悬浮 3D 舞台卡片），同时支持 `"fullbleed"` 满幅与 `"widescreen"` 16:9 横屏；
   - 横图或方图输入时自动围绕抠图主体居中安全取景或柔和延展环境，标题超宽自动缩放，多组卖点块自动防碰撞。
4. **100% 离线开源商业字库与确定性 3D 引擎（零外链过审）**：
   - 包内 `assets/fonts/` 直接内置 **18 款 SIL OFL 1.1 开源商业中英文字体（`.ttf`）**（覆盖高奢衬线、先锋潮牌宽体、球鞋压缩体、3C 科技体、极简无衬线、参数等宽、思源黑/宋及站酷小薇），支持中英混排逐字符基线对齐与 `cmap` 字形覆盖校验；
   - 包内内置 MIT 确定性时间轴 `assets/js/timeline-runtime.js`，彻底移除 `fonts.googleapis.com` 与 `cdn.jsdelivr.net` 外网依赖。

---

## 目录结构

```text
banana3-3d-poster/
├── SKILL.md                                 # 端内 Agent 执行规范与质量门槛
├── LICENSE                                  # MIT 开源许可证
├── README.md                                # 项目说明
├── requirements.txt                         # Python 基础依赖 (Pillow, NumPy)
├── assets/
│   ├── fonts/                               # 18 款内置 SIL OFL 1.1 中英文商业字体 (.ttf) 与 OFL.txt
│   └── js/
│       └── timeline-runtime.js              # 零外链 MIT 确定性时间轴运行时
├── references/
│   ├── input.md                             # JSON 字段契约、宿主工具映射、stdout 状态与错误码
│   ├── art-direction-and-typography.md      # 5 维商业文案、竖屏安全区与 3D 景深档位规范
│   └── font-catalog.md                      # 内置字体清单、9 大风格预设与 50 款字体别名映射
└── scripts/
    ├── render.py                            # 唯一固定合成入口（直出 MP4 + 6 帧质检图 + 离线工程包）
    ├── layer_builder.py                     # EXIF 校正、遮罩解析、原像素锁定拆层、多尺度背景修复与自适应竖屏取景
    ├── check_font_glyphs.py                 # Unicode cmap 字形检查与中英混排字体分段解析
    └── segment_macos.swift                  # 可选的 macOS 14+ 本地测试辅助分割（端内环境使用 subject_cutout）
```

---

## 快速运行示例

```bash
python3 'scripts/render.py' \
  --out 'demo_task' \
  --config-json '{
    "source": "inputs/photo.jpg",
    "mask": "inputs/mask.png",
    "canvas_mode": "vertical",
    "stage_theme": "dark",
    "font_style": "editorial",
    "depth_intensity": "medium",
    "motion_style": "showcase",
    "entry_style": "editorial_mask",
    "headline": {"left": "VO", "right": "GUE"},
    "top_left_tag": "ISSUE 09 // AUTUMN",
    "top_right_tag": "60FPS SPATIAL",
    "front_blocks": [
      {"side": "left", "en": "PURE SILK", "cn": "高定真丝廓形", "sub": "原生像素级多层立体景深"},
      {"side": "right", "en": "STUDIO LIGHT", "cn": "暗夜柔焦光影", "sub": "前后夹心空间文字穿插"}
    ],
    "bottom_left": {"brand": "ATELIER NOIR", "name": "秋冬视觉特辑", "spec": "1080×1920 · 60FPS"},
    "bottom_right": {"cn": "自成锋芒", "en": "TIMELESS EDITION"}
  }'
```

合成成功后：
- 唯一交付视频：`demo_task/outputs/final.mp4`
- 内部 6 帧质检联系表：`demo_task/work/qa_keyframes.png`
- 内部拆层透明通道质检图：`demo_task/work/qa_layers.png`
- 零外链离线 HyperFrames 工程包：`demo_task/bundle/index.html`

---

## 开源许可

- 代码采用 [MIT License](LICENSE) 开源（基于 [maobao-ai/banana3-3d-poster](https://github.com/maobao-ai/banana3-3d-poster) MIT 改造适配）。
- `assets/fonts/` 内置字体均遵循 [SIL Open Font License 1.1](assets/fonts/OFL.txt)。
