"""Command-line interface for piano-score-sync."""

from __future__ import annotations

import argparse
from pathlib import Path

from .jianpu_renderer import export_jianpu_pdf
from .midi_parser import parse_midi, score_to_musicxml_bytes
from .musicxml_parser import ParsedScore, parse_musicxml
from .staff_renderer import export_staff_pdf
from .video_composer import compose_score_video


def _load_input(input_path: Path, mode: str) -> tuple[ParsedScore, bytes]:
    ext = input_path.suffix.lower()
    if ext in (".mid", ".midi"):
        score = parse_midi(input_path, mode=mode)
        xml_bytes = score_to_musicxml_bytes(score)
        return score, xml_bytes
    score = parse_musicxml(input_path, mode=mode)
    xml_bytes = input_path.read_bytes()
    return score, xml_bytes


def _add_input_args(p: argparse.ArgumentParser) -> None:
    grp = p.add_mutually_exclusive_group(required=True)
    grp.add_argument("--input", help="Path to input .musicxml / .xml / .mid / .midi file.")
    grp.add_argument("--xml", help="Alias for --input (.musicxml / .xml).")
    grp.add_argument("--midi", help="Alias for --input (.mid / .midi).")


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="piano-score-sync",
        description="Convert MusicXML or MIDI to Jianpu / Five-Line Staff PDF and real-time highlighted score video synced with 3D piano hands (e.g. notefall.app).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_pdf = sub.add_parser("pdf", help="Export A4 paginated Jianpu or Five-Line Staff PDF.")
    _add_input_args(p_pdf)
    p_pdf.add_argument("--out", required=True, help="Path to output .pdf file.")
    p_pdf.add_argument("--notation", choices=["jianpu", "staff"], default="jianpu", help="jianpu (numbered) or staff (five-line).")
    p_pdf.add_argument("--mode", choices=["fixed", "movable"], default="fixed", help="For Jianpu: fixed = 1=C, movable = 1=key tonic.")
    p_pdf.add_argument("--measures-per-line", type=int, default=3, help="Measures per line for Jianpu (default: 3).")
    p_pdf.add_argument("--lines-per-page", type=int, default=6, help="Lines per A4 page for Jianpu (default: 6).")

    p_vid = sub.add_parser("video", help="Render highlighted Jianpu or Five-Line Staff video, optionally stitched with a notefall.app 3D hands MP4.")
    _add_input_args(p_vid)
    p_vid.add_argument("--out", required=True, help="Path to output .mp4 file.")
    p_vid.add_argument("--notation", choices=["jianpu", "staff"], default="jianpu", help="jianpu (numbered) or staff (five-line).")
    p_vid.add_argument("--mode", choices=["fixed", "movable"], default="fixed", help="For Jianpu: fixed = 1=C, movable = 1=key tonic.")
    p_vid.add_argument("--bottom-video", default=None, help="Optional 1080p MP4 from notefall.app (or similar) to stitch below.")
    p_vid.add_argument("--audio", default=None, help="Optional audio file (.mp3/.wav) when --bottom-video is not provided.")
    p_vid.add_argument("--fps", type=int, default=30, help="Frame rate (default: 30).")
    p_vid.add_argument("--crop-y", type=int, default=360, help="Top crop offset for bottom video (default: 360).")
    p_vid.add_argument("--crop-h", type=int, default=660, help="Crop height for bottom video (default: 660; 420+660=1080).")
    p_vid.add_argument("--measures-per-line", type=int, default=3, help="Measures per line for Jianpu (default: 3).")
    p_vid.add_argument("--crf", type=int, default=19, help="H.264 CRF quality (lower = sharper, default: 19).")

    args = parser.parse_args()
    in_path = Path(args.input or args.xml or args.midi)
    score, xml_bytes = _load_input(in_path, mode=args.mode)
    print(f"Loaded: {score.title} | {args.notation} | {score.key_label} | {score.beats}/{score.beat_type} | {score.tempo_bpm:.0f} BPM | {len(score.measures)} measures")

    if args.command == "pdf":
        if args.notation == "staff":
            out = export_staff_pdf(xml_bytes, args.out)
        else:
            out = export_jianpu_pdf(score, args.out, measures_per_line=args.measures_per_line, lines_per_page=args.lines_per_page)
        print(f"Saved PDF: {out} ({out.stat().st_size} bytes)")
    elif args.command == "video":
        out = compose_score_video(
            score,
            args.out,
            notation=args.notation,
            xml_bytes=xml_bytes,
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
