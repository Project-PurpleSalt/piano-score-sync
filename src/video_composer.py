"""Frame-by-frame highlighted Jianpu renderer and FFmpeg composer."""

from __future__ import annotations

import bisect
from pathlib import Path
import shutil
import subprocess
import tempfile

import numpy as np
from PIL import Image, ImageDraw

from .jianpu_renderer import build_jianpu_strip
from .musicxml_parser import ParsedScore
from .staff_renderer import build_staff_strip


def _require_ffmpeg() -> str:
    ff = shutil.which("ffmpeg")
    if not ff:
        raise FileNotFoundError("ffmpeg not found in PATH. Please install FFmpeg and add it to PATH.")
    return ff


def _probe_duration(path: Path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(r.stdout.strip())


def detect_audio_onset_s(media_path: Path, max_scan_s: float = 8.0, threshold: int = 300) -> float:
    """Detect the timestamp (seconds) of the first audible sample in a video or audio file."""
    r = subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-i", str(media_path), "-t", str(max_scan_s), "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
        capture_output=True,
    )
    if r.returncode != 0 or not r.stdout:
        return 0.0
    pcm = np.frombuffer(r.stdout, dtype=np.int16)
    hits = np.where(np.abs(pcm) > threshold)[0]
    return float(hits[0] / 16000.0) if len(hits) else 0.0


def compose_score_video(
    score: ParsedScore,
    out_mp4: str | Path,
    notation: str = "jianpu",
    xml_bytes: bytes | None = None,
    bottom_video: str | Path | None = None,
    audio_path: str | Path | None = None,
    fps: int = 30,
    width: int = 1920,
    top_height: int = 420,
    crop_y: int = 360,
    crop_h: int = 660,
    measures_per_line: int = 3,
    crf: int = 19,
) -> Path:
    """Render scrolling highlighted Jianpu or Five-Line Staff top video, optionally stitched above a 3D hands video."""
    ffmpeg = _require_ffmpeg()
    out_mp4 = Path(out_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    if notation == "staff":
        if xml_bytes is None:
            raise ValueError("xml_bytes is required when notation='staff'")
        strip, meta = build_staff_strip(xml_bytes, width=width)
    else:
        strip, meta = build_jianpu_strip(score, width=width, measures_per_line=measures_per_line)
    line_centers = meta["line_centers"]
    keyframes = meta["keyframes"]
    highlights = sorted(meta["highlights"], key=lambda h: h["st"])
    kf_times = [k[0] for k in keyframes]
    hl_starts = [h["st"] for h in highlights]
    max_hl_len = max((h["en"] - h["st"]) for h in highlights) if highlights else 2.5

    padded = Image.new("RGB", (width, strip.height + top_height * 2), (255, 255, 255))
    padded.paste(strip, (0, top_height))

    bot_path = Path(bottom_video) if bottom_video else None
    aud_path = Path(audio_path) if audio_path else None

    offset_s = 0.0
    if bot_path is not None:
        total_dur = _probe_duration(bot_path)
        offset_s = detect_audio_onset_s(bot_path)
    elif aud_path is not None:
        total_dur = _probe_duration(aud_path)
        offset_s = detect_audio_onset_s(aud_path)
    else:
        total_dur = max(1.0, score.total_duration_s)

    total_frames = int(round(total_dur * fps))

    cmd = [
        ffmpeg, "-loglevel", "error", "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{top_height}", "-r", str(fps), "-i", "-",
    ]
    if bot_path is not None:
        cmd.extend([
            "-i", str(bot_path),
            "-filter_complex", f"[1:v]crop={width}:{crop_h}:0:{crop_y}[bot];[0:v][bot]vstack=inputs=2[v]",
            "-map", "[v]", "-map", "1:a?",
            "-c:v", "libx264", "-preset", "fast", "-crf", str(crf), "-pix_fmt", "yuv420p",
            "-c:a", "copy", "-shortest", str(out_mp4),
        ])
    elif aud_path is not None:
        cmd.extend([
            "-i", str(aud_path),
            "-c:v", "libx264", "-preset", "fast", "-crf", str(crf), "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-shortest", str(out_mp4),
        ])
    else:
        cmd.extend([
            "-c:v", "libx264", "-preset", "fast", "-crf", str(crf), "-pix_fmt", "yuv420p",
            str(out_mp4),
        ])

    with tempfile.NamedTemporaryFile(prefix="pss_ff_", suffix=".log", delete=False) as err_fp:
        err_log = Path(err_fp.name)
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err_fp)
        cur_scroll_y = line_centers[0]
        try:
            for fi in range(total_frames):
                t = max(0.0, fi / float(fps) - offset_s)
                idx = bisect.bisect_right(kf_times, t) - 1
                if idx < 0:
                    li, cur_x = keyframes[0][1], keyframes[0][2]
                elif idx >= len(keyframes) - 1:
                    li, cur_x = keyframes[-1][1], keyframes[-1][2]
                else:
                    t0, l0, x0 = keyframes[idx]
                    t1, l1, x1 = keyframes[idx + 1]
                    li = l0
                    cur_x = (x0 + (x1 - x0) * ((t - t0) / (t1 - t0))) if (l0 == l1 and t1 > t0) else x0

                cur_scroll_y += (line_centers[li] - cur_scroll_y) * 0.22
                crop_top = int(round(cur_scroll_y + top_height - top_height * 0.5))
                frame = padded.crop((0, crop_top, width, crop_top + top_height))
                draw = ImageDraw.Draw(frame, "RGBA")

                # Soft green auxiliary playhead line
                draw.rectangle([cur_x - 3, 24, cur_x + 3, top_height - 20], fill=(34, 197, 94, 34))
                draw.line([(cur_x, 24), (cur_x, top_height - 20)], fill=(34, 197, 94, 125), width=2)

                # Real-time blue (left hand) & red (right hand) highlights
                lo = bisect.bisect_left(hl_starts, t - max_hl_len)
                hi = bisect.bisect_right(hl_starts, t)
                for h in highlights[lo:hi]:
                    if h["st"] <= t <= h["en"]:
                        is_left = h["hand"] == 1
                        is_held = h.get("held", False)
                        if is_left:
                            fill_c = (37, 99, 235, 42) if is_held else (37, 99, 235, 100)
                            ring_c = (59, 130, 246, 175) if is_held else (29, 78, 216, 235)
                        else:
                            fill_c = (239, 68, 68, 42) if is_held else (239, 68, 68, 100)
                            ring_c = (248, 113, 113, 175) if is_held else (220, 38, 38, 235)
                        for b in h["boxes"]:
                            y0 = b["y0"] + top_height - crop_top
                            y1 = b["y1"] + top_height - crop_top
                            if y1 < 0 or y0 > top_height:
                                continue
                            if h.get("ellipse"):
                                draw.ellipse([b["x0"], y0, b["x1"], y1], fill=fill_c, outline=ring_c, width=2)
                            else:
                                draw.rounded_rectangle([b["x0"], y0, b["x1"], y1], radius=7, fill=fill_c, outline=ring_c, width=2)

                draw.line([(0, top_height - 2), (width, top_height - 2)], fill=(215, 220, 228, 255), width=2)
                proc.stdin.write(frame.tobytes())
        except BrokenPipeError:
            pass
        finally:
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.close()
            rc = proc.wait()
    err_text = err_log.read_text(errors="ignore")
    err_log.unlink(missing_ok=True)
    if rc != 0:
        raise RuntimeError(f"FFmpeg failed (code {rc}): {err_text}")

    return out_mp4
