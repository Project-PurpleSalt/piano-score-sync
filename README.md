# piano-score-sync

**中文** | [English](README_EN.md)

一个轻量、开源的 Python 命令行工具，可将标准 **MusicXML** 钢琴谱一键转换为：

1. **双手简谱 A4 PDF** —— 支持 **固定调（`1 = C`）** 与 **首调（`1 = 当前调主音`）** 自由切换；支持和弦纵排、高低音点、附点、休止符、倚音、增减时线，以及**自动跨小节/跨行绘制延音连音线（`⌒`）**。
2. **实时高亮滚动简谱视频（`1920 × 420`）** —— **左手蓝色 / 右手红色**实时框选当前弹奏音符；**延音（连音线后半音）使用浅色半透明框**提示“按住不重弹”，配合淡绿色辅助竖线光标，切分节奏一目了然。
3. **一键拼合 [notefall.app](https://notefall.app) 3D 虚拟手视频** —— 自动检测首音偏移对齐、裁剪多余黑边，单次 FFmpeg 编码合成为高清 **`1920 × 1080` @ 30fps** 钢琴教学成品 MP4，保留施坦威 D 采样音色。

> **合规说明**：本工具只接收用户自己合法提供的标准 `.musicxml` / `.mp4` / 音频文件，**不包含任何爬虫、加密格式逆向或受版权保护的乐谱/音频**。

---

## 环境依赖

- **Python 3.10+**
- **FFmpeg**（含 `ffprobe`），并加入系统 `PATH`
- **Google Chrome** 或 **Microsoft Edge**（用于无头渲染高质量 SVG → PDF / PNG）

安装 Python 依赖：

```bash
pip install -r requirements.txt
```

---

## 快速上手

### 1. 导出双手简谱 PDF

```bash
# 固定调（1 = C）
python -m src.cli pdf --xml examples/example.musicxml --out out/demo_fixed.pdf --mode fixed

# 首调（1 = 当前曲目主音）
python -m src.cli pdf --xml examples/example.musicxml --out out/demo_movable.pdf --mode movable
```

### 2. 单独渲染上半屏实时高亮简谱视频

```bash
python -m src.cli video --xml examples/example.musicxml --out out/demo_top.mp4 --mode fixed
```

*(如需配音，可追加 `--audio 你的音频.mp3`。)*

### 3. 一键拼合 `notefall.app` 导出的 3D 手视频（输出 `1920 × 1080`）

```bash
python -m src.cli video \
  --xml your_score.musicxml \
  --bottom-video notefall_1080p30.mp4 \
  --out final_tutorial_1080p.mp4 \
  --mode fixed
```

---

## `notefall.app` 黄金参数抄作业表

配合免费、开源、无水印的在线 3D 钢琴可视化工具 [notefall.app](https://notefall.app) 导出下半屏视频时，按以下参数设置可以获得最适合**练琴看键位**的干净画面：

### 一、去掉拖尾与多余泛光（**`Effects`** 标签页）
- **`Particles`**：`OFF`（关闭粒子、雾气、飘丝与星光）
- **`Flash`**：`OFF`（关闭击键爆闪）
- **`Bloom`**：`OFF`（或将 `Glow strength` 降到 `0.10` 以下）
- **`Hit line`**：将 `Glow`、`Haze`、`Light on keys` 均调为 `0.00`

### 二、精准显示当前按下的琴键 + 提亮 3D 双手（**`Keyboard`** 标签页）
- **`Hit lights`**：`OFF`（避免旁边没按的白键被照成一片泛光）
- **`Key glow`**：`ON`，并将 **`Haze`** = `0.00`、**`Decay (s)`** = `0.00`–`0.03`
- **`Virtual hands (beta)`**：`ON`：
  - **`Brightness`**：调高至 `1.40` – `2.00`（关闭泛光后默认 `0.70` 会显得手部偏暗）
  - **`Hit light`**：`0.60` – `1.00`（保留指尖柔和反光）
- **`Keyboard and hands look`**：可尝试切换为 **`Photoreal`**，自然光影质感更好
- *(可选)* **`Key names`**：`ON`（`White keys` 或 `All keys`），直接在琴键显示音名

### 三、左右手配色与音符标注（**`Notes`** 标签页）
- **`Coloring` → `Type` → `By hand`**：对调为 **左手蓝色 / 右手红色**（与上半屏简谱高亮颜色一致）
- *(可选)* **`Note labels`**：`ON`（`Show` 可选 `Pitch` 音名、`Finger` 指法 1–5 或 `Both`）

### 四、导出参数
- **Format**：`Video and audio`（自带施坦威 D 三角钢琴采样音色）
- **Aspect ratio**：`16:9 wide`
- **Resolution**：`1080p`（`1920 × 1080`）
- **Frame rate**：`30 fps`（与 `--fps 30` 默认值一致）
- **Codec**：`H.264 + AAC (MP4)`

*(提示：`notefall.app` 会将视觉设置保存在浏览器本地存储中，正常关机、重启电脑或关闭标签页都不会丢失；只要使用同一个浏览器且不清除网站数据即可长期复用。)*

---

## 项目结构

```text
piano-score-sync/
├─ src/
│  ├─ musicxml_parser.py   # 通用 MusicXML 解析器（任意调/拍/速/变速，支持固定调与首调）
│  ├─ jianpu_renderer.py   # SVG/HTML 简谱 PDF 与 1920px 滚动长图渲染引擎
│  ├─ video_composer.py    # 逐帧高亮渲染、首音自动对齐与 FFmpeg 单次编码拼合
│  └─ cli.py               # 统一命令行入口
├─ examples/
│  └─ example.musicxml     # 原创公版示例曲（E♭大调，含和弦、附点、连音线）
├─ requirements.txt
├─ LICENSE                 # MIT 协议
├─ README.md               # 中文说明（默认）
└─ README_EN.md            # English README
```

## 开源协议

[MIT License](LICENSE)
