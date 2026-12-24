"""Command-line interface for piano-score-sync."""

from __future__ import annotations

import argparse
from pathlib import Path

from .jianpu_renderer import export_jianpu_pdf
from .musicxml_parser import parse_musicxml
from .video_composer import compose_jianpu_video


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="piano-score-sync",
        description="Convert MusicXML to Jianpu PDF and real-time highlighted score video synced with 3D piano hands (e.g. notefall.app).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_pdf = sub.add_parser("pdf", help="Export A4 paginated two-hand Jianpu PDF.")
    p_pdf.add_argument("--xml", required=True, help="Path to input .musicxml file.")
    p_pdf.add_argument("--out", required=True, help="Path to output .pdf file.")
    p_pdf.add_argument("--mode", choices=["fixed", "movable"], default="fixed", help="fixed = 1=C, movable = 1=key tonic.")
    p_pdf.add_argument("--measures-per-line", type=int, default=3, help="Measures per line (default: 3).")
    p_pdf.add_argument("--lines-per-page", type=int, default=6, help="Lines per A4 page (default: 6).")

    p_vid = sub.add_parser("video", help="Render highlighted Jianpu video, optionally stitched with a notefall.app 3D hands MP4.")
    p_vid.add_argument("--xml", required=True, help="Path to input .musicxml file.")
    p_vid.add_argument("--out", required=True, help="Path to output .mp4 file.")
    p_vid.add_argument("--mode", choices=["fixed", "movable"], default="fixed", help="fixed = 1=C, movable = 1=key tonic.")
    p_vid.add_argument("--bottom-video", default=None, help="Optional 1080p MP4 from notefall.app (or similar) to stitch below.")
    p_vid.add_argument("--audio", default=None, help="Optional audio file (.mp3/.wav) when --bottom-video is not provided.")
    p_vid.add_argument("--fps", type=int, default=30, help="Frame rate (default: 30).")
    p_vid.add_argument("--crop-y", type=int, default=360, help="Top crop offset for bottom video (default: 360).")
    p_vid.add_argument("--crop-h", type=int, default=660, help="Crop height for bottom video (default: 660; 420+660=1080).")
    p_vid.add_argument("--measures-per-line", type=int, default=3, help="Measures per line (default: 3).")
    p_vid.add_argument("--crf", type=int, default=19, help="H.264 CRF quality (lower = sharper, default: 19).")

    args = parser.parse_args()
    score = parse_musicxml(args.xml, mode=args.mode)
    print(f"Loaded: {score.title} | {score.key_label} | {score.beats}/{score.beat_type} | {score.tempo_bpm:.0f} BPM | {len(score.measures)} measures")

    if args.command == "pdf":
        out = export_jianpu_pdf(
            score,
            args.out,
            measures_per_line=args.measures_per_line,
            lines_per_page=args.lines_per_page,
        )
        print(f"Saved PDF: {out} ({out.stat().st_size} bytes)")
    elif args.command == "video":
        out = compose_jianpu_video(
            score,
            args.out,
            bottom_video=args.bottom_video,
            audio_path=args.audio,
            fps=args.fps,
            crop_y=args.crop_y,
            crop_h=args.crop_h,
            measures_per_line=args.measures_per_line,
            crf=args.crf,
        )
        print(f"Saved MP4: {out} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
