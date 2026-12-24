# piano-score-sync

[中文](README.md) | **English**

A lightweight, open-source Python CLI tool that turns standard **MusicXML** or **MIDI** piano scores into:

1. **Five-Line Staff & Jianpu A4 PDFs**
   - **Five-Line Staff (`--notation staff`)**: publication-grade grand-staff engraving powered by **Verovio WASM**.
   - **Jianpu / Numbered Notation (`--notation jianpu`)**: supports both **Fixed-Do (`1 = C`)** and **Movable-Do (`1 = tonic`)**, chords, octave dots, dotted notes, rests, grace notes, and **automatic tie arcs (`⌒`)** across barlines and line breaks.
2. **Real-time highlighted scrolling score video (`1920 × 420`)**
   - Exact **notehead ellipses** on five-line staff / **digit boxes** on Jianpu — **blue for left hand, red for right hand**, with softer outlines for held/tied Jianpu notes and a subtle green playhead line.
3. **One-command stitch with [notefall.app](https://notefall.app) 3D virtual hands**
   - Automatically detects audio onset offset, crops unused dark space, and produces a crisp **`1920 × 1080` @ 30fps** tutorial MP4 in a single FFmpeg pass.

> **Compliance note:** This repository only accepts standard **`.musicxml` / `.xml` / `.mid` / `.midi` / `.mp4` / audio** files provided by the user. It intentionally contains no scrapers, decryption utilities, or copyrighted scores.
>
> **Input tip:** Prefer **MusicXML** for complex scores (explicit hand assignment, ties, and enharmonic spelling). **`.mid` / `.midi`** files also work directly via the built-in zero-dependency parser with automatic hand splitting and 16th-note quantization.

---

## Requirements

- **Python 3.10+**
- **FFmpeg** (with `ffprobe`) available in `PATH`
- **Google Chrome** or **Microsoft Edge** (used headless for crisp SVG-to-PDF/PNG rendering)
- *Internet access to `verovio.org` is needed for `--notation staff` to load Verovio WASM*

Install Python dependencies:

```bash
pip install -r requirements.txt
```

---

## Quick Start

### 1. Export PDF (Five-Line Staff or Jianpu)

```bash
# Five-Line Staff PDF (Verovio)
python -m src.cli pdf --xml examples/example.musicxml --notation staff --out out/demo_staff.pdf

# Jianpu PDF — Fixed-Do (1 = C)
python -m src.cli pdf --xml examples/example.musicxml --notation jianpu --mode fixed --out out/demo_fixed.pdf

# Jianpu PDF — Movable-Do (1 = key tonic)
python -m src.cli pdf --xml examples/example.musicxml --notation jianpu --mode movable --out out/demo_movable.pdf

# Direct MIDI input (either staff or jianpu)
python -m src.cli pdf --midi your_song.mid --notation staff --out out/from_midi_staff.pdf
python -m src.cli pdf --midi your_song.mid --notation jianpu --mode fixed --out out/from_midi_jianpu.pdf
```

### 2. Render standalone highlighted score video

```bash
# Five-Line Staff notehead highlights
python -m src.cli video --xml examples/example.musicxml --notation staff --out out/demo_staff_top.mp4

# Jianpu highlights
python -m src.cli video --xml examples/example.musicxml --notation jianpu --mode fixed --out out/demo_jianpu_top.mp4
```

*(Optionally pass `--audio path/to/audio.mp3`, or use `--midi your_song.mid` instead of `--xml`.)*

### 3. Stitch with a `notefall.app` 3D hands video (`1920 × 1080`)

```bash
# 3D hands + Five-Line Staff notehead highlights
python -m src.cli video \
  --input your_score.musicxml \
  --notation staff \
  --bottom-video notefall_1080p30.mp4 \
  --out final_staff_1080p.mp4

# 3D hands + Fixed-Do Jianpu highlights
python -m src.cli video \
  --input your_score.musicxml \
  --notation jianpu \
  --mode fixed \
  --bottom-video notefall_1080p30.mp4 \
  --out final_jianpu_1080p.mp4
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
│  ├─ midi_parser.py       # Zero-dependency pure-Python MIDI parser & MusicXML exporter
│  ├─ jianpu_renderer.py   # SVG/HTML Jianpu PDF & 1920px strip renderer
│  ├─ staff_renderer.py    # Verovio WASM Five-Line Staff PDF & notehead coordinate renderer
│  ├─ video_composer.py    # Frame-by-frame highlight & FFmpeg stitcher
│  └─ cli.py               # Unified CLI (--input/--xml/--midi, --notation jianpu|staff)
├─ examples/
│  └─ example.musicxml     # Original public-domain demo score (Eb major, ties, chords)
├─ requirements.txt
├─ LICENSE
├─ README.md               # Chinese README (default)
└─ README_EN.md            # English README
```

## License

[MIT License](LICENSE)
