# 内置开源商业字体目录与离线授权规范

本 Skill 在 `assets/fonts/` 内完整打包了 **18 款 SIL Open Font License 1.1（OFL）开源商业中英文字体文件（`.ttf`）**，并在 `scripts/check_font_glyphs.py` 中内置了全部 50 款常见商业字体名称的离线确定性映射与中英混排逐字符回退机制。运行时**零外网请求**，不访问 `fonts.googleapis.com` 或外部 CDN。

---

## 1. 九大商业风格预设 (`font_style`)

| `font_style` 预设值 | 大标题 (`display`) | 辅助规格 (`spec`) | 参数等宽 (`mono`) | 中文主字族 (`chinese`) | 适用商业品类 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `"editorial"` *(默认)* | Playfair Display | Montserrat | JetBrains Mono | Noto Serif SC | 时尚杂志封面、人物写真、高定穿搭 |
| `"luxury"` | Cormorant Garamond | Montserrat | IBM Plex Mono | Noto Serif SC | 高奢皮具、高级定制、艺术展览海报 |
| `"beauty"` | Cinzel | Montserrat | IBM Plex Mono | Noto Serif SC | 香水香氛、护肤彩妆、珠宝腕表 |
| `"streetwear"` | Syne | Space Grotesk | JetBrains Mono | Noto Sans SC Black | 先锋潮牌、太阳镜、青年街头企划 |
| `"athletic"` | Bebas Neue | Oswald | JetBrains Mono | Noto Sans SC Black | 运动球鞋、户外冲锋衣、健身与汽车 |
| `"industrial"` | Oswald | Space Grotesk | JetBrains Mono | Noto Sans SC | 工业设计、机械工具、硬核装备 |
| `"tech3c"` | Orbitron | Inter | IBM Plex Mono | Noto Sans SC | 3C 音频耳机、电竞外设、未来感数码 |
| `"minimal"` | Inter ExtraBold | Inter | IBM Plex Mono | Noto Sans SC | 极简科技、智能家居、现代生活方式 |
| `"guochao"` | Cinzel | Montserrat | JetBrains Mono | ZCOOL XiaoWei | 东方器物、新中式茶饮、国风商业视觉 |

---

## 2. 包内直装字体文件清单 (`assets/fonts/`)

| 类别 | 内置 `.ttf` 文件 | 标准字体名（可用于 `fonts` 字段） | 开源协议 |
| :--- | :--- | :--- | :--- |
| 高奢杂志衬线 | `PlayfairDisplay-Black.ttf` | `Playfair Display` | SIL OFL 1.1 |
| 古典细衬线 | `CormorantGaramond-Bold.ttf` | `Cormorant Garamond` | SIL OFL 1.1 |
| 雕刻罗马衬线 | `Cinzel-Bold.ttf` | `Cinzel` | SIL OFL 1.1 |
| 先锋宽体无衬线 | `Syne-ExtraBold.ttf` | `Syne` | SIL OFL 1.1 |
| 重型海报黑体 | `ArchivoBlack-Regular.ttf` | `Archivo Black` | SIL OFL 1.1 |
| 紧凑运动窄体 | `Oswald-Bold.ttf` | `Oswald` | SIL OFL 1.1 |
| 摩天高窄标题体 | `BebasNeue-Regular.ttf` | `Bebas Neue` | SIL OFL 1.1 |
| 科技几何宽体 | `Orbitron-Black.ttf` | `Orbitron` | SIL OFL 1.1 |
| 现代极简无衬线 | `Inter-SemiBold.ttf` / `Inter-ExtraBold.ttf` | `Inter` / `Inter ExtraBold` | SIL OFL 1.1 |
| 几何都市无衬线 | `Montserrat-Bold.ttf` | `Montserrat` | SIL OFL 1.1 |
| 现代工程无衬线 | `SpaceGrotesk-Bold.ttf` | `Space Grotesk` | SIL OFL 1.1 |
| 技术参数等宽 | `JetBrainsMono-Bold.ttf` / `IBMPlexMono-SemiBold.ttf` | `JetBrains Mono` / `IBM Plex Mono` | SIL OFL 1.1 |
| 商业现代黑体（中文） | `NotoSansSC-Bold.ttf` / `NotoSansSC-Black.ttf` | `Noto Sans SC` / `Noto Sans SC Black` | SIL OFL 1.1 |
| 商业高阶宋体（中文） | `NotoSerifSC-Bold.ttf` | `Noto Serif SC` | SIL OFL 1.1 |
| 东方人文展示体（中文） | `ZCOOLXiaoWei-Regular.ttf` | `ZCOOL XiaoWei` | SIL OFL 1.1 |

> 此外，`fonts` 字段同时兼容原 50 款商业目录中的同风格别名（如 `Bodoni Moda`、`DM Serif Display`、`Anton`、`Unbounded`、`Plus Jakarta Sans`、`Poppins`、`Space Mono`、`Source Han Sans SC` 等），脚本会自动离线映射至上方同风格内置 `.ttf`，不会报错或发起网络下载。

---

## 3. 字库校验与分发要求

- 复制、打包、上传或分发本 Skill 时，必须完整保留 `assets/fonts/` 下的 `.ttf` 文件、`FONTS_MANIFEST.json` 及 `assets/fonts/OFL.txt` 许可证全文。
- `scripts/render.py` 在合成前通过 `scripts/check_font_glyphs.py` 扫描全部文案字符的 Unicode `cmap`；若 `headline` 中出现中英混排（如 `"SOLAR 曜石"`），英文字母自动采用 `display` 字体、中文字符自动无缝切换至配对的 `chinese` 字体并对齐基线；遇到超出字库的罕见字符或 Emoji 会直接返回 `MISSING_GLYPHS` 错误码，绝不输出缺字方框。
