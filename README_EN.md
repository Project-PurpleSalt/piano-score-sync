# piano-score-sync

[中文](README.md) | **English**

A lightweight, open-source Python CLI tool that turns standard **MusicXML** piano scores into:

1. **Two-hand Jianpu (numbered notation) A4 PDF** — supports both **Fixed-Do (`1 = C`)** and **Movable-Do (`1 = tonic`)**, chords, octave dots, dotted notes, rests, grace notes, and **automatic tie arcs (`⌒`)** across barlines and line breaks.
2. **Real-time highlighted scrolling Jianpu video (`1920 × 420`)** — left hand highlighted in **blue**, right hand in **red**, **held/tied notes** shown with a softer outline so you know not to re-strike, plus a soft green playhead line.
3. **One-command stitch with [notefall.app](https://notefall.app) 3D virtual hands** — automatically detects audio onset offset, crops unused dark space, and produces a crisp **`1920 × 1080` @ 30fps** tutorial MP4 in a single FFmpeg pass.

> **Compliance note:** This repository only accepts standard `.musicxml` / `.mid` / `.mp4` files provided by the user. It intentionally contains no scrapers, decryption utilities, or copyrighted scores.

---

## Requirements

- **Python 3.10+**
- **FFmpeg** (with `ffprobe`) available in `PATH`
- **Google Chrome** or **Microsoft Edge** (used headless for crisp SVG-to-PDF/PNG rendering)

Install Python dependencies:

```bash
pip install -r requirements.txt
```

---

## Quick Start

### 1. Export a two-hand Jianpu PDF

```bash
# Fixed-Do (1 = C)
python -m src.cli pdf --xml examples/example.musicxml --out out/demo_fixed.pdf --mode fixed

# Movable-Do (1 = key tonic)
python -m src.cli pdf --xml examples/example.musicxml --out out/demo_movable.pdf --mode movable
```

### 2. Render standalone highlighted Jianpu video

```bash
python -m src.cli video --xml examples/example.musicxml --out out/demo_top.mp4 --mode fixed
```

*(Optionally pass `--audio path/to/audio.mp3` to attach audio.)*

### 3. Stitch with a `notefall.app` 3D hands video (`1920 × 1080`)

```bash
python -m src.cli video \
  --xml your_score.musicxml \
  --bottom-video notefall_1080p30.mp4 \
  --out final_tutorial_1080p.mp4 \
  --mode fixed
```

---

## Recommended `notefall.app` Settings Cheat-Sheet

If you export the bottom-half 3D hands video from [notefall.app](https://notefall.app) (free, open-source, no watermarks), these exact settings give the cleanest, most readable result for practice:

### Remove trails & distracting bloom (**`Effects`** tab)
- **`Particles`** → `OFF` (removes sparks, wisps, fog, and stars)
- **`Flash`** → `OFF` (removes hit flashes)
- **`Bloom`** → `OFF` (or lower `Glow strength` below `0.10`)
- **`Hit line`** → set `Glow`, `Haze`, `Light on keys` to `0.00`

### Show exact pressed keys (**`Keyboard`** tab)
- **`Hit lights`** → `OFF` (prevents neighbor white keys from washing out)
- **`Key glow`** → `ON`, set **`Haze`** = `0.00` and **`Decay (s)`** = `0.00`–`0.03`
- **`Virtual hands (beta)`** → `ON`:
  - **`Brightness`**: `1.40` – `2.00` (default `0.70` looks dark once `Hit lights` is off)
  - **`Hit light`**: `0.60` – `1.00` (subtle key reflection on fingers)
- **`Keyboard and hands look`**: try **`Photoreal`** for softer natural lighting
- *(Optional)* **`Key names`** → `ON` (`White keys` or `All keys`)

### Hand coloring & labels (**`Notes`** tab)
- **`Coloring` → `Type` → `By hand`** (swap to **Blue Left / Red Right** to match the score highlights)
- *(Optional)* **`Note labels`** → `ON` (`Show`: `Pitch`, `Finger`, or `Both`)

### Export settings
- **Format**: `Video and audio` (includes Steinway D sampled audio)
- **Aspect ratio**: `16:9 wide`
- **Resolution**: `1080p` (`1920 × 1080`)
- **Frame rate**: `30 fps` (matches `--fps 30` default)
- **Codec**: `H.264 + AAC (MP4)`

*(Tip: `notefall.app` stores visual settings in your browser's local storage — normal shutdowns and closing the tab will keep them intact as long as you use the same browser and don't clear site data.)*

---

## Project Structure

```text
piano-score-sync/
├─ src/
│  ├─ musicxml_parser.py   # MusicXML parser (any key/meter/tempo, Fixed & Movable Do)
│  ├─ jianpu_renderer.py   # SVG/HTML Jianpu PDF & 1920px strip renderer
│  ├─ video_composer.py    # Frame-by-frame highlight & FFmpeg stitcher
│  └─ cli.py               # Unified CLI entry point
├─ examples/
│  └─ example.musicxml     # Original public-domain demo score (Eb major, ties, chords)
├─ requirements.txt
├─ LICENSE
├─ README.md               # Chinese README (default)
└─ README_EN.md            # English README
```

## License

[MIT License](LICENSE)
