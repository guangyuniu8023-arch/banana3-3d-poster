---
name: banana3-3d-poster
description: 将单张人物写真、商品静物、潮牌穿搭、球鞋数码或杂志大片制作成 60fps 商业级 3D 空间文字动态海报视频（MP4）。默认 1080×1920 竖屏（可选满幅或横屏），100% 锁定原主体像素零变形，结合卖点驱动 5 维商业文案与前后夹心 Z 轴立体穿插动效。宿主看图填 JSON，使用现成抠图工具和包内固定合成脚本单命令出片，内置离线开源商业字体与自动背景修复，不临时写代码或改脚本。
license: "MIT"
---

# 3D 空间文字动态海报（端内固定脚本版）

**看图规划 5 维文案 → 现成工具抠图并投放文件 → 固定脚本单命令合成 MP4 与质检图 → 私下看图验收 → 发布唯一 MP4 视频卡片。**

原主体像素 100% 保留，不重绘人脸或商品结构。默认输出 **1080×1920 竖屏 60fps MP4**，适配手机竖屏观看与安全区。普通任务仅需 **1 次抠图 + 1 次固定合成命令**：包内固定脚本自动完成前景 RGBA 拆层、被遮挡背景多尺度纹理修复、离线商业字体排版、真 3D 多层玻璃透视运镜合成及 6 帧关键画面质检图导出。不联网拉取字体或 CDN 脚本，不写临时文件，不修改包内代码。

## 执行

1. **看图并规划 5 维商业排版 JSON（严格遵循“三区极简留白法则”）。** 观察原图主体特征、核心商业卖点、自然景深层次、高光色彩与负空间，按 [商业排版与空间层级规范](references/art-direction-and-typography.md) 与 [内置开源字体目录](references/font-catalog.md) 确定：
   - **文案内容（少即是多，严禁填满全部槽位）**：整张海报默认只放 **3 个核心视觉文字区**：① 顶部大刊头主标题 `headline`（必填，精炼 1～2 个英文大词或 2～4 个汉字，拆为 `left` 与 `right` 两半）；② **最多 1 组**核心前景卖点块 `front_blocks`（放在人物/商品旁最空旷干净的一侧负空间，或仅用一个左上微型品牌标 `top_left_tag`）；③ 右下角大号中文主标语 `bottom_right`。**默认省略 `top_right_tag` 与 `bottom_left`**，避免四角塞满碎字！用户提供指定文案时逐字保留；未提供时原创简练高阶短句，不编造真实人名、水印或虚假技术参数（严禁把 `"1080P · 60FPS"` 等视频编码字样写进海报画面文案）。
   - **字体风格**：选择匹配的 `font_style` 预设（`editorial`、`luxury`、`beauty`、`streetwear`、`athletic`、`industrial`、`tech3c`、`minimal`、`guochao`），或通过 `fonts` 指定具体内置字体名。
   - **画幅与舞台**：默认省略 `canvas_mode`（即 `"vertical"` 1080×1920 竖屏悬浮舞台卡片）；用户明确要求满屏无边框时填 `"fullbleed"`，明确要求横屏时填 `"widescreen"`。舞台底色 `stage_theme` 按画面明暗选 `"dark"`（默认暗黑棚拍）或 `"apple-gray"`（苹果银灰棚拍）。
   - **空间层级与动效**：默认将大标题置于主体背后的夹心层（`plate-text-back`），卖点与品牌信息置于主体前方悬浮层（`plate-front`）；按品类气质选择进场方式 `entry_style`（`bilateral`、`counter_stack`、`editorial_mask`、`zero_g_scale`）、景深强度 `depth_intensity`（`low`、`medium`、`high`）与动效模式 `motion_style`（`showcase` 含多层玻璃 3D 侧转展开，`subtle` 为柔和悬浮视差）。字段约束见 [输入与运行说明](references/input.md)。

2. **取得并投放真实文件。**
   - 用宿主现成抠图工具 `subject_cutout` 选中目标前景主体（保留完整头发、肢体、手持物、佩戴物或商品主体结构），取得与原图**等尺寸、同位置**的灰度遮罩或透明 PNG。画面存在明确分离的“中景物体 + 近景主主体”时，可分别抠图并按**从远到近**顺序填入 `masks` 数组（最多 4 层前景）；单主体直接填 `mask`。
   - 调用 `sandbox_upload_files` 将原图与抠图结果投放到 `/workspace`，使用上传返回的真实工作区相对路径。
   - 调用 `sandbox_upload_skills` 将完整 Skill 包投放到沙箱（已有有效投放路径时直接复用）。不得把素材代号（如 `user_image_xxx`）、`hostpath` 或 URL 当作沙箱本地路径。工具映射见 [宿主工具与路径](references/input.md#宿主工具与路径)。

3. **执行唯一固定合成命令。** 只替换包路径、输出目录和 JSON 参数；工作目录为沙箱根目录 `/workspace`（`cwd` 填 `"."`）：

```text
python3 '<包路径>/scripts/render.py' --out '<工作区内本次输出目录>' --config-json '<本次任务的 JSON 对象>'
```

   - **硬性执行边界**：不要另开命令写 JSON 文件、写 HTML、探测依赖、联网装包、读取脚本源码或自写截图脚本；不要写内联 Python、临时适配器或修改包内任何文件。
   - 整个 JSON 必须作为 `--config-json` 的单个参数传入。Bash 中用单引号包裹路径和 JSON；JSON 内部若含 ASCII 单引号，在 Shell 层写成 `'\''`。

4. **按 stdout JSON 状态续接。**
   - `status: "success"`：单命令已生成最终 MP4（`artifact.relative_path`）与 6 帧关键画面质检图（`qa.keyframes_relative_path`），直接进入第 5 步验收发布。
   - `status: "needs_hyperframes_render"`（仅当沙箱缺少本地视频编码器时触发）：脚本已完成零外链离线项目包（`bundle.relative_path`，根目录含 `index.html`）与 6 帧质检图；先按第 5 步查看质检图，通过后调用 `render_hyperframes_video` 按 `render_params` 提交云渲染，等待异步终态拿到最终 MP4 沙箱路径后再发布。
   - `status: "needs_background"`（仅在显式开启 `background.mode: "seedream"` 且沙箱无固定 API 配置时触发）：读取 `background.reference_image.relative_path` 与 `background.prompt`，用宿主生图编辑工具选 Seedream 5.0 Pro 生成一次，上传后在原 JSON 增加 `background.image` 并在同一 `--out` 重跑一次固定命令。默认 `auto` 模式不会进入此分支。
   - `status: "failed"`：依据 `error.code` 与 `error.remedy` 处理，全任务最多进行 **1 次**有明确依据的 JSON 参数或抠图修正后重跑同一命令，不循环重试。

5. **私下看图质检并发布唯一 MP4。**
   - **私下看图**：调用 `sandbox_download_files`，**只传 `file_paths`**（包含 `qa.keyframes_relative_path`，**省略 `publish_file_paths`**），查看 6 个关键时间点的合成画面。
   - **发布视频卡片**：通过下方质量门槛后，调用 `sandbox_download_files`，将最终 MP4 的工作区相对路径（`artifact.relative_path`）**同时原样填入 `file_paths` 和 `publish_file_paths`**，并**等待异步发布终态回调**。
   - **交付禁令**：**严禁使用 `send_markdown_card` 发布、补发或代替视频成片**；严禁将遮罩、拆层图、`qa_keyframes.png`、`bundle/index.html` 或 `report.json` 混入 `publish_file_paths` 交付给用户。仅安装 Skill 或缺少原图素材时不执行合成。

## 质量门槛

- **主体像素零变形**：前景主体 `L2..LN` 的核心像素 100% 取自原图，人脸五官、商品结构、材质纹理与比例零重绘、零漂移；主体完整不被异常截断（横图或方图转默认竖屏卡片时，由脚本自动围绕主体安全取景或柔和延展环境）。
- **干净背景与真实景深**：`L1` 背景中已消除前景主体轮廓，在左右视差摆动与多层玻璃 3D 侧转展开（`-16° ~ -31°`）时无双重残影、无黑边露底、无图层穿模（严格单调 Z 轴排序）。
- **排版可读与安全区**：后置大标题虽与主体局部穿插遮挡，但核心字形必须一眼可读，不被主体完全挡死，也不超出卡片左右边界；前景卖点、角标与底部品牌语互不重叠，且完整处于手机竖屏安全区内。
- **零外链与完整字形**：全部中英文字体与时间轴脚本均取自包内离线资产，`checks.glyph_coverage` 为 `"ok"`（无缺字方框），`checks.external_network_urls` 为 `0`。

## 对客沟通与停止准则

- 严格遵守宿主 System Prompt：全程使用简体中文；每次发起 Skill / Tool 调用前必须先输出一段不超过 25 个字符、不含任何省略号（`...` / `…`）的普通文本中间态；不暴露内部素材代号、沙箱路径、工具名称、错误码或脚本细节。
- 最终 MP4 通过 `sandbox_download_files` 确认发布成功后，按宿主视频完成规范以 `🎥 ` 开头简短收尾（15～38 字，含完成谓语并承接作品主体或风格特征），随后结束本轮，不再追加多余调用。
- 修正一次后仍失败、视觉质检不合格或发布受阻时，立即停止，不发布缺陷视频，并用自然简洁的中文如实说明当前状态。
