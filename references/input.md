# 输入与运行说明

## JSON 配置字段

Agent 观察原图后直接构造 JSON 对象传入 `--config-json`，不要求用户手写 JSON，也不另开命令写配置文件或临时脚本。

| 字段 | 要求 | 类型与说明 |
| :--- | :--- | :--- |
| `source` | **必填** | 原图在沙箱中的真实相对路径（如 `"inputs/source.jpg"`）；脚本自动按 EXIF 校正方向。 |
| `mask` | **单主体必填** | `subject_cutout` 导出的抠图文件路径（灰度遮罩或透明 RGBA PNG），须与原图等尺寸、同位置。与 `masks` 二选一。 |
| `masks` | 多层景深可选 | 1～4 个抠图路径组成的数组，按**从远（中景）到近（最前景主主体）**排列；脚本自动做遮挡差集防重影。 |
| `headline` | **必填** | 顶部后置大刊头。支持字符串（如 `"VOGUE"`）或对象 `{"left": "VO", "right": "GUE"}`。建议 4～10 个字母或 2～4 个汉字（总长不超过 26 字符）；省略 `top_ratio`/`top_px` 时脚本自动锚定在上方刊头黄金区（`6%~22%`）并与主体顶部产生自然穿插。 |
| `front_blocks` | 推荐 **1 项**（最多 2 项） | 前景悬浮核心卖点数组，优先只放 **1 组**在画面留白最干净的一侧（优先 `"side": "right"` 或中下部以天然避开短视频平台左中动态水印）：`[{"side": "right", "en": "PURE SILK", "cn": "高定真丝廓形", "sub": "立体剪裁与柔光垂坠"}]`。背景纹理较杂时可设 `"pill": true` 开启半透毛玻璃衬底。 |
| `back_blocks` | 默认省略 | 后置层辅助文案数组（0～2 项），仅在特殊夹心版式需要时使用。 |
| `top_left_tag` | 可选（精炼单角标） | 左上角微型品牌/刊号角标（如 `"ATELIER // 09"`），已有 `front_blocks` 时可省略。 |
| `top_right_tag` | **默认省略** | 右上角角标，默认不填以保持顶部呼吸感。 |
| `bottom_left` | **默认省略** | 左下角规格栏 `{"brand": "...", "name": "...", "spec": "..."}`；已有 `bottom_right` 时默认省略，严禁写入 `"1080P · 60FPS"` 等视频格式字样。 |
| `bottom_right` | 推荐填写 | 右下角强力商业主标语：`{"cn": "自在松弛", "en": "TIMELESS VIBE"}`（中文建议 4 字以内，醒目有力）。 |
| `canvas_mode` | 可选 | 默认 **`"vertical"`**（`1080×1920` 竖屏舞台悬浮卡片，适配手机观看）；可选 `"fullbleed"`（`1080×1920` 竖屏满画幅无边框）或 `"widescreen"`（`1920×1080` 横屏舞台）。 |
| `orientation` | 可选 | 仅在 `canvas_mode: "fullbleed"` 时生效：默认 `"vertical"`（`1080×1920`），可选 `"landscape"`（`1920×1080`）或 `"auto"`。 |
| `stage_theme` | 可选 | 默认 `"dark"`（暗黑高光辐射棚拍底）；可选 `"apple-gray"`（苹果浅银灰棚拍底）。 |
| `accent_color` | 可选 | `#RRGGBB` 强调色（用于英文卖点标签、底部副标与暗色舞台氛围光）；省略时自动从主体高饱和像素提取和谐高光色。 |
| `font_style` | 可选 | 字体风格预设，默认 `"editorial"`；可选 `"editorial"`、`"luxury"`、`"beauty"`、`"streetwear"`、`"athletic"`、`"industrial"`、`"tech3c"`、`"minimal"`、`"guochao"`。 |
| `fonts` | 可选 | 显式覆盖四类字体角色：`{"display": "...", "spec": "...", "mono": "...", "chinese": "..."}`，支持全部 50 款商业字体名离线映射，详见 [内置开源字体目录](font-catalog.md)。 |
| `depth_intensity` | 可选 | 3D 视差与立体展开强度：`"low"`（轻奢微动）、`"medium"`（默认，稳重商业立体感）、`"high"`（强烈视觉冲击）。 |
| `motion_style` | 可选 | 默认 `"showcase"`（含第三幕多层玻璃 3D 侧转展开与回正）；可选 `"subtle"`（全程柔和悬浮视差，不展开玻璃板）。 |
| `entry_style` | 可选 | 文字进场编排：`"bilateral"`（默认，左右双向聚拢）、`"counter_stack"`（错位对向滑入）、`"editorial_mask"`（杂志刊头垂直遮罩升起）、`"zero_g_scale"`（反重力纵向下落锁焦）。 |
| `explode_plates` | 可选 | 布尔值；默认在 `motion_style: "showcase"` 时为 `true`，`"subtle"` 时为 `false`。 |
| `levitate_hero` | 可选 | 布尔值，默认 `false`；设为 `true` 时主主体附加轻微正弦失重悬浮呼吸感（适合球鞋、耳机、香水瓶、腕表等独立静物，半身人像建议保持 `false`）。 |
| `duration` | 可选 | 视频时长（秒），范围 `4.0`～`20.0`，默认 `10.0`。 |
| `fps` | 可选 | 帧率，范围 `24`～`60`，默认 `60`。 |
| `trim_border` | 可选 | 布尔值，默认 `true`；自动同步裁除原图四周纯色黑边/白边，不触碰主体像素。 |
| `background` | 可选 | 背景生成策略。默认省略（`{"mode": "auto"}`），由脚本单命令内置多尺度纹理扩散修复干净背景 `L1`；可选 Seedream 补全见下方[可选背景补全](#可选背景补全)。 |

---

## 宿主工具与路径

严格按宿主真实提供的 Tool Schema 传参，不猜测未声明字段，不在沙箱内编写命令适配器。

| 步骤 | 宿主工具与调用准则 |
| :--- | :--- |
| **1. 主体抠图** | `subject_cutout`：选中目标人物或商品（含连带手持物、服饰配件），导出与原图等尺寸、同位置的透明 PNG 或灰度遮罩。 |
| **2. 投放素材** | `sandbox_upload_files`：传入原图与抠图结果的 `alias`（或 `uri`）及相对于 `/workspace` 的 `target_path`（如 `"work_3d/source.jpg"`、`"work_3d/mask.png"`），后续一律使用返回确认的沙箱相对路径。 |
| **3. 投放 Skill 包** | `sandbox_upload_skills`：将已确认的完整 Skill 包投放到当前沙箱，取得真实包路径（必须包含 `scripts/` 与 `assets/`）。 |
| **4. 单命令合成** | `sandbox_exec_command`：`cwd` 设为 `"."`（即 `/workspace`），执行下方固定 `python3` 命令。 |
| **5. 私下看图质检** | `sandbox_download_files`：**仅传 `file_paths`**（填入 `qa.keyframes_relative_path`），**省略 `publish_file_paths`**，在内部检查 6 帧关键画面。 |
| **6. 备选云渲染** | `render_hyperframes_video`：仅当 stdout 返回 `status: "needs_hyperframes_render"` 时调用，使用 `bundle.relative_path` 与 `render_params` 提交并等待实际 MP4 完成（若只返回视频 alias，先用 `sandbox_upload_files` 放入沙箱取真实相对路径）。 |
| **7. 发布成片卡片** | `sandbox_download_files`：将最终 MP4 的工作区相对路径**同时填入 `file_paths` 和 `publish_file_paths`**，等待异步终态成功；**禁止使用 `send_markdown_card` 发布视频成片**。 |

---

## 固定命令与 Shell 转义

```text
python3 '<包路径>/scripts/render.py' --out '<工作区内本次输出目录>' --config-json '<本次任务的 JSON 对象>'
```

- 工作目录固定为 `/workspace`（`cwd: "."`）；`source`、`mask` 及 `--out` 均使用相对于 `/workspace` 的路径（例如 `--out 'poster_run_01'`），不使用绝对路径或 `..`。
- 整个 JSON 对象作为单个命令行参数传递。Bash 外层用单引号包裹；JSON 字符串统一用双引号；若英文文案中含撇号 `'`，在 Shell 单引号内必须写为 `'\''`。
- 兼容接口（仅供本地离线测试）：`--config <json文件路径>` 或 `--config -`（标准输入）。端内执行统一使用 `--config-json`。

### 调用示例（三区极简大片推荐结构）

```bash
python3 'skills/banana3-3d-poster/scripts/render.py' \
  --out 'poster_task_01' \
  --config-json '{"source":"poster_task_01/in/photo.jpg","mask":"poster_task_01/in/mask.png","canvas_mode":"vertical","stage_theme":"dark","font_style":"editorial","depth_intensity":"medium","motion_style":"showcase","entry_style":"editorial_mask","headline":{"left":"VO","right":"GUE"},"front_blocks":[{"side":"left","en":"SILK TAILORING","cn":"高定真丝廓形","sub":"立体剪裁与柔光垂坠"}],"bottom_right":{"cn":"自成锋芒","en":"TIMELESS SILHOUETTE"}}'
```

---

## 返回字段与错误恢复

### `status: "success"`

| stdout 字段 | 含义 |
| :--- | :--- |
| `artifact.relative_path` | 最终 MP4 相对于 `/workspace` 的 POSIX 路径（如 `"poster_task_01/outputs/final.mp4"`），直接用于 `sandbox_download_files` 发布。 |
| `artifact.canvas` / `fps` / `duration` | 实际输出分辨率（默认 `[1080, 1920]`）、帧率与时长。 |
| `qa.keyframes_relative_path` | 6 帧关键画面联系表相对路径（`"poster_task_01/work/qa_keyframes.png"`），仅用于内部看图质检，**禁止发布**。 |
| `qa.layers_relative_path` | 拆层与透明通道回叠质检图路径（`"poster_task_01/work/qa_layers.png"`），内部备查，**禁止发布**。 |
| `bundle.relative_path` | 零外链离线 HyperFrames 工程目录（含 `index.html` 与本地字体/脚本资产）。 |
| `checks` | `glyph_coverage: "ok"`、`pixel_locked_foreground: true`、`external_network_urls: 0` 及各图层透明度统计。 |
| `visual_review` | 固定为 `"not_performed"`，提醒 Agent 发布前必须通过 `sandbox_download_files` 查看 `qa_keyframes.png`。 |

### 常见错误码与单次修正边界

全任务最多允许 **1 次**有明确原因的修正，随后重跑同一固定命令；不得修改包内脚本或循环尝试：

| `error.code` | 原因与唯一允许的修正动作 |
| :--- | :--- |
| `INVALID_CONFIG` / `COPY_TOO_LONG` | JSON 字段拼写、枚举值或标题超长（>26 字符）；修正 JSON 参数后重跑一次。 |
| `FILE_NOT_FOUND` | 素材未上传或误传了 alias/宿主路径；确认 `sandbox_upload_files` 返回的真实相对路径后重跑。 |
| `MASK_SIZE_MISMATCH` / `EMPTY_MASK` / `FULL_WHITE_MASK` / `OPAQUE_COLOR_MASK` | 抠图结果被缩放裁切、为空或未带透明通道/灰度；重新用 `subject_cutout` 导出等尺寸结果并上传。 |
| `MISSING_GLYPHS` | 文案含生僻符号或 Emoji 超出字库；替换为常规中英文与标点后重跑。 |
| `VIDEO_ENCODE_FAILED` / `BACKGROUND_API_FAILED` | 运行环境或外部接口故障；立即停止并按宿主 SP 用简短中文说明未能完成，不刷重试。 |

---

## 可选背景补全

默认情况下（省略 `background` 或 `{"mode": "auto"}`），固定脚本在同一命令内通过多尺度金字塔扩散与边缘 2D 纹理延续自动消除 `L1` 中的主体轮廓，并配合前后 1.10x 同倍率零光晕对齐与光学景深柔化，无需额外调用生图模型即可在 1 次沙箱命令内完成高质量合成。

仅当用户明确要求大幅度爆炸视角且主体占据画面核心大面积复杂结构、需要用生成模型补全完整背景纹理时，可传入 `"background": {"mode": "seedream", "scene": "<简短描述主体背后接触的真实背景材质与光线>"}`：
1. 若沙箱已配置 `ARK_API_KEY`（或 `SEEDREAM_API_KEY`）与模型 ID，脚本内部自动请求一次并锁死非主体区原图像素；
2. 若沙箱无固定密钥，stdout 返回 `status: "needs_background"`（退出码 `2`），提供 `background.reference_image.relative_path`（品红色标出待补缺区）与 `background.prompt`；宿主使用现成生图编辑工具选 Seedream 5.0 Pro 生成一次，上传结果后在原 JSON 增加 `"background": {"image": "<上传后相对路径>"}`，保持 `--out` 与其余参数不变再执行一次同一固定命令。
