"""General-purpose MusicXML parser for two-staff piano scores.

Supports:
- Any key signature (fifths), time signature (beats/beat-type), and tempo (including mid-score changes)
- Two staves (staff 1 = Right Hand, staff 2 = Left Hand) via <backup> / <forward>
- Chords (<chord/>), rests, dots, grace notes, and ties (<tie type="start|stop"/>)
- Conversion to either Fixed-Do (1 = C) or Movable-Do (1 = key tonic) Jianpu degrees
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import xml.etree.ElementTree as ET

STEP_TO_NUM = {"C": 1, "D": 2, "E": 3, "F": 4, "G": 5, "A": 6, "B": 7}
STEP_TO_SEMITONE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
FIFTHS_TO_MAJOR_KEY = {
    -7: ("C♭", 11), -6: ("G♭", 6), -5: ("D♭", 1), -4: ("A♭", 8), -3: ("E♭", 3),
    -2: ("B♭", 10), -1: ("F", 5), 0: ("C", 0), 1: ("G", 7), 2: ("D", 2),
    3: ("A", 9), 4: ("E", 4), 5: ("B", 11), 6: ("F♯", 6), 7: ("C♯", 1),
}
MAJOR_SCALE_OFFSETS = [0, 2, 4, 5, 7, 9, 11]  # degrees 1..7


@dataclass
class NoteElem:
    step: int       # 1..7 (Fixed-Do or Movable-Do degree)
    octave: int     # 4 = middle octave (0 dots)
    alter: int = 0  # -1 flat, 0 natural, +1 sharp
    midi: int = 60
    tie_start: bool = False
    tie_stop: bool = False


@dataclass
class NoteEvent:
    staff: int                  # 1 = Right Hand, 2 = Left Hand
    tick: int                   # start tick inside measure (relative to divisions)
    duration: int               # duration in ticks
    note_type: int              # 1=whole, 2=half, 4=quarter, 8=eighth, 16=16th, 32=32nd
    dots: int = 0
    is_rest: bool = False
    is_grace: bool = False
    elems: list[NoteElem] = field(default_factory=list)


@dataclass
class MeasureData:
    number: int
    ticks: int
    start_time_s: float
    duration_s: float
    fifths: int
    beats: int
    beat_type: int
    tempo_bpm: float
    notes: list[NoteEvent] = field(default_factory=list)


@dataclass
class ParsedScore:
    title: str
    composer: str
    divisions: int
    fifths: int
    beats: int
    beat_type: int
    tempo_bpm: float
    mode: str  # "fixed" or "movable"
    key_label: str
    total_duration_s: float
    measures: list[MeasureData]


def _local_tag(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def _find(el: ET.Element, name: str) -> ET.Element | None:
    for child in el:
        if _local_tag(child.tag) == name:
            return child
    return None


def _findall(el: ET.Element, name: str) -> list[ET.Element]:
    return [c for c in el if _local_tag(c.tag) == name]


def _text(el: ET.Element | None, default: str = "") -> str:
    return (el.text or "").strip() if el is not None and el.text else default


def _type_to_int(t_name: str, duration: int, divisions: int) -> int:
    mapping = {
        "whole": 1, "half": 2, "quarter": 4, "eighth": 8,
        "16th": 16, "32nd": 32, "64th": 64,
    }
    if t_name in mapping:
        return mapping[t_name]
    ratio = duration / max(divisions, 1)
    if ratio >= 3.5:
        return 1
    if ratio >= 1.75:
        return 2
    if ratio >= 0.75:
        return 4
    if ratio >= 0.35:
        return 8
    return 16


def midi_to_movable(midi_note: int, tonic_pc: int) -> tuple[int, int, int]:
    """Convert MIDI pitch to (degree 1..7, octave relative to tonic, alter -1/0/+1)."""
    # Choose middle-C-like reference tonic in octave 4 (MIDI 60..71)
    tonic_c4 = 60 + tonic_pc
    diff = midi_note - tonic_c4
    oct_offset = diff // 12
    pc = diff % 12
    octave = 4 + oct_offset
    if pc in MAJOR_SCALE_OFFSETS:
        return MAJOR_SCALE_OFFSETS.index(pc) + 1, octave, 0
    # Prefer sharp for ascending chromatic tone except flat 3/6/7
    flat_map = {1: (2, -1), 3: (3, -1), 6: (7, -1), 8: (6, -1), 10: (7, -1)}
    deg, alt = flat_map[pc]
    return deg, octave, alt


def parse_musicxml(xml_path: str | Path, mode: str = "fixed") -> ParsedScore:
    """Parse a MusicXML file into structured measures with exact timing in seconds."""
    if mode not in ("fixed", "movable"):
        raise ValueError(f"Unsupported mode: {mode!r} (expected 'fixed' or 'movable')")

    path = Path(xml_path)
    tree = ET.parse(path)
    root = tree.getroot()

    title = path.stem
    work = _find(root, "work")
    if work is not None:
        title = _text(_find(work, "work-title"), title)

    composer = ""
    ident = _find(root, "identification")
    if ident is not None:
        for cr in _findall(ident, "creator"):
            if cr.attrib.get("type", "").lower() == "composer":
                composer = _text(cr)
                break

    part = _find(root, "part")
    if part is None:
        raise ValueError("No <part> element found in MusicXML")

    divisions = 480
    fifths = 0
    beats = 4
    beat_type = 4
    tempo_bpm = 120.0
    cur_time_s = 0.0

    init_fifths = None
    init_beats = None
    init_beat_type = None
    init_tempo = None
    measures_out: list[MeasureData] = []

    for m_idx, m_el in enumerate(_findall(part, "measure")):
        attr = _find(m_el, "attributes")
        if attr is not None:
            div_el = _find(attr, "divisions")
            if div_el is not None:
                divisions = int(_text(div_el, str(divisions)))
            key_el = _find(attr, "key")
            if key_el is not None:
                fifths = int(_text(_find(key_el, "fifths"), str(fifths)))
            time_el = _find(attr, "time")
            if time_el is not None:
                beats = int(_text(_find(time_el, "beats"), str(beats)))
                beat_type = int(_text(_find(time_el, "beat-type"), str(beat_type)))

        # Check measure-level tempo directions
        for dir_el in _findall(m_el, "direction"):
            sound_el = _find(dir_el, "sound")
            if sound_el is not None and "tempo" in sound_el.attrib:
                try:
                    tempo_bpm = float(sound_el.attrib["tempo"])
                except ValueError:
                    pass

        if init_fifths is None:
            init_fifths = fifths
            init_beats = beats
            init_beat_type = beat_type
            init_tempo = tempo_bpm

        expected_ticks = int(round(divisions * beats * (4.0 / beat_type)))
        sec_per_tick = (60.0 / max(tempo_bpm, 1.0)) / float(divisions)
        tonic_name, tonic_pc = FIFTHS_TO_MAJOR_KEY.get(fifths, ("C", 0))

        tick = 0
        last_note_by_staff: dict[int, NoteEvent] = {}
        events: list[NoteEvent] = []
        max_tick = expected_ticks

        for child in m_el:
            tag = _local_tag(child.tag)
            if tag == "backup":
                d = int(_text(_find(child, "duration"), "0"))
                tick = max(0, tick - d)
            elif tag == "forward":
                d = int(_text(_find(child, "duration"), "0"))
                tick += d
                max_tick = max(max_tick, tick)
            elif tag == "note":
                is_grace = _find(child, "grace") is not None
                is_chord = _find(child, "chord") is not None
                is_rest = _find(child, "rest") is not None
                dur = 0 if is_grace else int(_text(_find(child, "duration"), "0"))
                staff_id = int(_text(_find(child, "staff"), "1"))
                if staff_id not in (1, 2):
                    staff_id = 1 if staff_id < 2 else 2
                t_name = _text(_find(child, "type"))
                dots = len(_findall(child, "dot"))
                n_type = _type_to_int(t_name, dur, divisions)

                tie_start = False
                tie_stop = False
                for tie_el in _findall(child, "tie"):
                    tt = tie_el.attrib.get("type", "")
                    if tt == "start":
                        tie_start = True
                    elif tt == "stop":
                        tie_stop = True

                elem = None
                if not is_rest:
                    p_el = _find(child, "pitch")
                    if p_el is not None:
                        step_ch = _text(_find(p_el, "step"), "C").upper()
                        alter_val = int(float(_text(_find(p_el, "alter"), "0")))
                        oct_val = int(_text(_find(p_el, "octave"), "4"))
                        midi_num = (oct_val + 1) * 12 + STEP_TO_SEMITONE.get(step_ch, 0) + alter_val
                        if mode == "fixed":
                            deg = STEP_TO_NUM.get(step_ch, 1)
                            disp_oct = oct_val
                            disp_alt = alter_val
                        else:
                            deg, disp_oct, disp_alt = midi_to_movable(midi_num, tonic_pc)
                        elem = NoteElem(
                            step=deg,
                            octave=disp_oct,
                            alter=disp_alt,
                            midi=midi_num,
                            tie_start=tie_start,
                            tie_stop=tie_stop,
                        )

                if is_chord and staff_id in last_note_by_staff and elem is not None:
                    last_note_by_staff[staff_id].elems.append(elem)
                    continue

                ev = NoteEvent(
                    staff=staff_id,
                    tick=tick,
                    duration=dur,
                    note_type=n_type,
                    dots=dots,
                    is_rest=is_rest,
                    is_grace=is_grace,
                    elems=[elem] if elem is not None else [],
                )
                events.append(ev)
                if not is_grace:
                    last_note_by_staff[staff_id] = ev
                    tick += dur
                    max_tick = max(max_tick, tick)

        m_dur_s = max_tick * sec_per_tick
        measures_out.append(MeasureData(
            number=m_idx + 1,
            ticks=max_tick,
            start_time_s=cur_time_s,
            duration_s=m_dur_s,
            fifths=fifths,
            beats=beats,
            beat_type=beat_type,
            tempo_bpm=tempo_bpm,
            notes=events,
        ))
        cur_time_s += m_dur_s

    init_tonic_name, _ = FIFTHS_TO_MAJOR_KEY.get(init_fifths or 0, ("C", 0))
    key_label = "1 = C（固定调）" if mode == "fixed" else f"1 = {init_tonic_name}（首调）"

    return ParsedScore(
        title=title,
        composer=composer,
        divisions=divisions,
        fifths=init_fifths or 0,
        beats=init_beats or 4,
        beat_type=init_beat_type or 4,
        tempo_bpm=init_tempo or 120.0,
        mode=mode,
        key_label=key_label,
        total_duration_s=cur_time_s,
        measures=measures_out,
    )
