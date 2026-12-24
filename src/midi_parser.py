"""Zero-dependency Standard MIDI File (.mid/.midi) parser & MusicXML serializer.

Supports Format 0 and Format 1 MIDI files:
- Reads PPQ, tempo changes, time signatures, and key signatures
- Separates two hands (multi-track -> track 0/1; single-track -> split at middle C / MIDI 60)
- Quantizes notes cleanly to a 16th-note grid per measure into ParsedScore
- Exports valid MusicXML 3.1 so the Verovio staff renderer can render MIDI files directly
"""

from __future__ import annotations

from pathlib import Path
import struct
import xml.etree.ElementTree as ET
from xml.dom import minidom

from .musicxml_parser import (
    FIFTHS_TO_MAJOR_KEY,
    MeasureData,
    NoteElem,
    NoteEvent,
    ParsedScore,
    STEP_TO_NUM,
    midi_to_movable,
)

PC_TO_FLAT = {
    0: ("C", 0), 1: ("D", -1), 2: ("D", 0), 3: ("E", -1), 4: ("E", 0), 5: ("F", 0),
    6: ("G", -1), 7: ("G", 0), 8: ("A", -1), 9: ("A", 0), 10: ("B", -1), 11: ("B", 0),
}
PC_TO_SHARP = {
    0: ("C", 0), 1: ("C", 1), 2: ("D", 0), 3: ("D", 1), 4: ("E", 0), 5: ("F", 0),
    6: ("F", 1), 7: ("G", 0), 8: ("G", 1), 9: ("A", 0), 10: ("A", 1), 11: ("B", 0),
}
TYPE_NAMES = {1: "whole", 2: "half", 4: "quarter", 8: "eighth", 16: "16th", 32: "32nd"}


def _read_vlq(buf: bytes, pos: int) -> tuple[int, int]:
    val = 0
    while True:
        b = buf[pos]
        pos += 1
        val = (val << 7) | (b & 0x7F)
        if not (b & 0x80):
            return val, pos


def _parse_smf(path: Path) -> tuple[int, list[tuple[int, int, int, int]], list[tuple[int, float]], int, tuple[int, int]]:
    """Return (ppq, notes[(start_tick, end_tick, pitch, track_idx)], tempos[(tick, bpm)], fifths, (beats, beat_type))."""
    data = path.read_bytes()
    if data[:4] != b"MThd":
        raise ValueError(f"Not a valid MIDI file: {path}")
    hdr_len, _fmt, n_tracks, ppq = struct.unpack(">IHHH", data[4:14])
    pos = 8 + hdr_len

    tempos: list[tuple[int, float]] = []
    fifths = 0
    beats, beat_type = 4, 4
    notes: list[tuple[int, int, int, int]] = []

    for tr_idx in range(n_tracks):
        if pos + 8 > len(data) or data[pos : pos + 4] != b"MTrk":
            break
        tr_len = struct.unpack(">I", data[pos + 4 : pos + 8])[0]
        pos += 8
        end_pos = min(len(data), pos + tr_len)
        tick = 0
        running_status = 0
        active: dict[tuple[int, int], int] = {}

        while pos < end_pos:
            dt, pos = _read_vlq(data, pos)
            tick += dt
            if pos >= end_pos:
                break
            b = data[pos]
            if b == 0xFF:
                pos += 1
                meta_type = data[pos]
                pos += 1
                mlen, pos = _read_vlq(data, pos)
                mdata = data[pos : pos + mlen]
                pos += mlen
                if meta_type == 0x51 and len(mdata) == 3:
                    us_per_beat = int.from_bytes(mdata, "big")
                    if us_per_beat > 0:
                        tempos.append((tick, 60_000_000.0 / us_per_beat))
                elif meta_type == 0x58 and len(mdata) >= 2:
                    beats = mdata[0]
                    beat_type = 1 << mdata[1]
                elif meta_type == 0x59 and len(mdata) >= 1:
                    fifths = int.from_bytes(mdata[:1], "big", signed=True)
                elif meta_type == 0x2F:
                    break
            elif b in (0xF0, 0xF7):
                pos += 1
                slen, pos = _read_vlq(data, pos)
                pos += slen
            else:
                if b & 0x80:
                    status = b
                    pos += 1
                    running_status = status
                else:
                    status = running_status
                msg_type = status & 0xF0
                ch = status & 0x0F
                if msg_type in (0xC0, 0xD0):
                    pos += 1
                    continue
                if pos + 1 >= end_pos:
                    break
                p1, p2 = data[pos], data[pos + 1]
                pos += 2
                if msg_type == 0x90 and p2 > 0:
                    key = (ch, p1)
                    if key in active:
                        st = active.pop(key)
                        if tick > st:
                            notes.append((st, tick, p1, tr_idx))
                    active[key] = tick
                elif msg_type == 0x80 or (msg_type == 0x90 and p2 == 0):
                    key = (ch, p1)
                    if key in active:
                        st = active.pop(key)
                        if tick > st:
                            notes.append((st, tick, p1, tr_idx))

        for (_ch, pitch), st in active.items():
            if tick > st:
                notes.append((st, tick, pitch, tr_idx))
        pos = end_pos

    if not tempos:
        tempos = [(0, 120.0)]
    tempos.sort(key=lambda x: x[0])
    return ppq, notes, tempos, fifths, (beats, beat_type)


def _quantize_duration(dur_ticks: int, ppq: int) -> tuple[int, int, int]:
    """Return (quantized_ticks, note_type, dots)."""
    unit = max(1, ppq // 4)  # 16th-note unit
    # Candidate durations in 16th-note units: whole..16th (incl. dotted)
    candidates = [
        (16, 1, 0), (12, 2, 1), (8, 2, 0), (6, 4, 1),
        (4, 4, 0), (3, 8, 1), (2, 8, 0), (1, 16, 0),
    ]
    u_val = max(1.0, dur_ticks / float(unit))
    best = min(candidates, key=lambda c: abs(c[0] - u_val))
    return best[0] * unit, best[1], best[2]


def _pitch_to_spelled(midi_note: int, fifths: int) -> tuple[str, int, int]:
    pc = midi_note % 12
    oct_val = (midi_note // 12) - 1
    table = PC_TO_FLAT if fifths < 0 else PC_TO_SHARP
    step_ch, alt = table[pc]
    return step_ch, alt, oct_val


def parse_midi(midi_path: str | Path, mode: str = "fixed") -> ParsedScore:
    """Parse a standard MIDI file into a ParsedScore compatible with jianpu_renderer & video_composer."""
    if mode not in ("fixed", "movable"):
        raise ValueError(f"Unsupported mode: {mode!r}")

    path = Path(midi_path)
    ppq, raw_notes, tempos, fifths, (beats, beat_type) = _parse_smf(path)
    if not raw_notes:
        raise ValueError(f"No note events found in MIDI file: {path}")

    # Decide hand assignment: if >= 2 tracks contain notes, lowest avg pitch track = LH (staff 2)
    note_tracks = sorted(set(n[3] for n in raw_notes))
    lh_track = None
    if len(note_tracks) >= 2:
        avgs = {tr: sum(n[2] for n in raw_notes if n[3] == tr) / sum(1 for n in raw_notes if n[3] == tr) for tr in note_tracks}
        lh_track = min(avgs, key=avgs.get)

    meas_ticks = int(round(ppq * beats * (4.0 / beat_type)))
    max_tick = max(n[1] for n in raw_notes)
    n_measures = max(1, (max_tick + meas_ticks - 1) // meas_ticks)
    unit = max(1, ppq // 4)
    tonic_name, tonic_pc = FIFTHS_TO_MAJOR_KEY.get(fifths, ("C", 0))

    # Build time map helper for tempo changes
    def tick_to_sec(target_tick: int) -> float:
        sec = 0.0
        cur_t = 0
        cur_bpm = tempos[0][1]
        for tt, bpm in tempos:
            if tt >= target_tick:
                break
            if tt > cur_t:
                sec += ((tt - cur_t) / float(ppq)) * (60.0 / cur_bpm)
                cur_t = tt
            cur_bpm = bpm
        sec += ((target_tick - cur_t) / float(ppq)) * (60.0 / cur_bpm)
        return sec

    # Group quantized note pieces by (measure_idx, staff, quant_tick_in_measure)
    grouped: dict[tuple[int, int, int], list[tuple[int, int, bool, bool]]] = {}
    for st, en, pitch, tr in raw_notes:
        staff = (2 if tr == lh_track else 1) if lh_track is not None else (2 if pitch < 60 else 1)
        q_st = int(round(st / float(unit))) * unit
        q_en = max(q_st + unit, int(round(en / float(unit))) * unit)

        cur = q_st
        is_first = True
        while cur < q_en:
            mi = cur // meas_ticks
            if mi >= n_measures:
                break
            m_end = (mi + 1) * meas_ticks
            piece_end = min(q_en, m_end)
            piece_dur = piece_end - cur
            tie_start = piece_end < q_en
            tie_stop = not is_first
            key = (mi, staff, cur - mi * meas_ticks)
            grouped.setdefault(key, []).append((pitch, piece_dur, tie_start, tie_stop))
            cur = piece_end
            is_first = False

    measures_out: list[MeasureData] = []
    for mi in range(n_measures):
        m_st_tick = mi * meas_ticks
        m_en_tick = m_st_tick + meas_ticks
        m_st_s = tick_to_sec(m_st_tick)
        m_dur_s = max(0.01, tick_to_sec(m_en_tick) - m_st_s)
        bpm_here = tempos[0][1]
        for tt, bpm in tempos:
            if tt <= m_st_tick:
                bpm_here = bpm

        evs: list[NoteEvent] = []
        for staff in (1, 2):
            ticks_here = sorted(t for (m_i, sf, t) in grouped if m_i == mi and sf == staff)
            for t in ticks_here:
                pieces = grouped[(mi, staff, t)]
                # Use the shortest/most representative duration for chord display
                rep_dur = min(p[1] for p in pieces)
                q_dur, n_type, dots = _quantize_duration(rep_dur, ppq)
                elems: list[NoteElem] = []
                for pitch, _pd, t_st, t_sp in pieces:
                    if mode == "fixed":
                        step_ch, alt, oct_val = _pitch_to_spelled(pitch, fifths)
                        deg = STEP_TO_NUM[step_ch]
                    else:
                        deg, oct_val, alt = midi_to_movable(pitch, tonic_pc)
                    elems.append(NoteElem(
                        step=deg,
                        octave=oct_val,
                        alter=alt,
                        midi=pitch,
                        tie_start=t_st,
                        tie_stop=t_sp,
                    ))
                evs.append(NoteEvent(
                    staff=staff,
                    tick=t,
                    duration=q_dur,
                    note_type=n_type,
                    dots=dots,
                    is_rest=False,
                    is_grace=False,
                    elems=elems,
                ))

        measures_out.append(MeasureData(
            number=mi + 1,
            ticks=meas_ticks,
            start_time_s=m_st_s,
            duration_s=m_dur_s,
            fifths=fifths,
            beats=beats,
            beat_type=beat_type,
            tempo_bpm=bpm_here,
            notes=evs,
        ))

    key_label = "1 = C（固定调）" if mode == "fixed" else f"1 = {tonic_name}（首调）"
    return ParsedScore(
        title=path.stem,
        composer="",
        divisions=ppq,
        fifths=fifths,
        beats=beats,
        beat_type=beat_type,
        tempo_bpm=tempos[0][1],
        mode=mode,
        key_label=key_label,
        total_duration_s=tick_to_sec(n_measures * meas_ticks),
        measures=measures_out,
    )


def score_to_musicxml_bytes(score: ParsedScore) -> bytes:
    """Serialize any ParsedScore into clean MusicXML 3.1 bytes for Verovio staff rendering."""
    root = ET.Element("score-partwise", {"version": "3.1"})
    work = ET.SubElement(root, "work")
    ET.SubElement(work, "work-title").text = score.title
    if score.composer:
        ident = ET.SubElement(root, "identification")
        ET.SubElement(ident, "creator", {"type": "composer"}).text = score.composer

    pl = ET.SubElement(root, "part-list")
    sp = ET.SubElement(pl, "score-part", {"id": "P1"})
    ET.SubElement(sp, "part-name").text = "Piano"

    part = ET.SubElement(root, "part", {"id": "P1"})
    for idx, m in enumerate(score.measures):
        mel = ET.SubElement(part, "measure", {"number": str(m.number)})
        if idx == 0:
            attr = ET.SubElement(mel, "attributes")
            ET.SubElement(attr, "divisions").text = str(score.divisions)
            key = ET.SubElement(attr, "key")
            ET.SubElement(key, "fifths").text = str(m.fifths)
            ET.SubElement(key, "mode").text = "major"
            tm = ET.SubElement(attr, "time")
            ET.SubElement(tm, "beats").text = str(m.beats)
            ET.SubElement(tm, "beat-type").text = str(m.beat_type)
            ET.SubElement(attr, "staves").text = "2"
            c1 = ET.SubElement(attr, "clef", {"number": "1"})
            ET.SubElement(c1, "sign").text = "G"
            ET.SubElement(c1, "line").text = "2"
            c2 = ET.SubElement(attr, "clef", {"number": "2"})
            ET.SubElement(c2, "sign").text = "F"
            ET.SubElement(c2, "line").text = "4"
            d_el = ET.SubElement(mel, "direction", {"placement": "above"})
            dt = ET.SubElement(d_el, "direction-type")
            mt = ET.SubElement(dt, "metronome")
            ET.SubElement(mt, "beat-unit").text = "quarter"
            ET.SubElement(mt, "per-minute").text = str(int(round(m.tempo_bpm)))
            ET.SubElement(d_el, "sound", {"tempo": f"{m.tempo_bpm:.2f}"})

        for si, staff_id in enumerate((1, 2)):
            if si == 1:
                bk = ET.SubElement(mel, "backup")
                ET.SubElement(bk, "duration").text = str(m.ticks)
            s_notes = sorted([n for n in m.notes if n.staff == staff_id], key=lambda n: (n.tick, 0 if n.is_grace else 1))
            cursor = 0
            for n in s_notes:
                if n.tick > cursor:
                    gap = n.tick - cursor
                    r_el = ET.SubElement(mel, "note")
                    ET.SubElement(r_el, "rest")
                    ET.SubElement(r_el, "duration").text = str(gap)
                    ET.SubElement(r_el, "voice").text = str(staff_id)
                    ET.SubElement(r_el, "staff").text = str(staff_id)
                    cursor = n.tick
                if n.tick < cursor and not n.is_grace:
                    # Skip overlapping note start to preserve valid MusicXML timeline
                    continue
                if n.is_rest:
                    n_el = ET.SubElement(mel, "note")
                    ET.SubElement(n_el, "rest")
                    ET.SubElement(n_el, "duration").text = str(max(1, n.duration))
                    ET.SubElement(n_el, "voice").text = str(staff_id)
                    ET.SubElement(n_el, "type").text = TYPE_NAMES.get(n.note_type, "quarter")
                    ET.SubElement(n_el, "staff").text = str(staff_id)
                    cursor += n.duration
                else:
                    avail = max(1, m.ticks - cursor)
                    dur = min(max(1, n.duration), avail) if not n.is_grace else 0
                    for ei, e in enumerate(n.elems):
                        n_el = ET.SubElement(mel, "note")
                        if n.is_grace:
                            ET.SubElement(n_el, "grace")
                        if ei > 0:
                            ET.SubElement(n_el, "chord")
                        step_ch, alt, oct_val = _pitch_to_spelled(e.midi, m.fifths)
                        p_el = ET.SubElement(n_el, "pitch")
                        ET.SubElement(p_el, "step").text = step_ch
                        if alt != 0:
                            ET.SubElement(p_el, "alter").text = str(alt)
                        ET.SubElement(p_el, "octave").text = str(oct_val)
                        if not n.is_grace:
                            ET.SubElement(n_el, "duration").text = str(dur)
                        if e.tie_start:
                            ET.SubElement(n_el, "tie", {"type": "start"})
                        if e.tie_stop:
                            ET.SubElement(n_el, "tie", {"type": "stop"})
                        ET.SubElement(n_el, "voice").text = str(staff_id)
                        ET.SubElement(n_el, "type").text = TYPE_NAMES.get(n.note_type, "quarter")
                        for _ in range(n.dots):
                            ET.SubElement(n_el, "dot")
                        ET.SubElement(n_el, "staff").text = str(staff_id)
                        if e.tie_start or e.tie_stop:
                            nt = ET.SubElement(n_el, "notations")
                            if e.tie_start:
                                ET.SubElement(nt, "tied", {"type": "start"})
                            if e.tie_stop:
                                ET.SubElement(nt, "tied", {"type": "stop"})
                    if not n.is_grace:
                        cursor += dur
            if cursor < m.ticks:
                r_el = ET.SubElement(mel, "note")
                ET.SubElement(r_el, "rest")
                ET.SubElement(r_el, "duration").text = str(m.ticks - cursor)
                ET.SubElement(r_el, "voice").text = str(staff_id)
                ET.SubElement(r_el, "staff").text = str(staff_id)

        if idx == len(score.measures) - 1:
            bl = ET.SubElement(mel, "barline", {"location": "right"})
            ET.SubElement(bl, "bar-style").text = "light-heavy"

    raw = ET.tostring(root, encoding="utf-8")
    pretty = minidom.parseString(raw).toprettyxml(indent="  ", encoding="utf-8")
    lines = pretty.splitlines(keepends=True)
    doctype = b'<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 3.1 Partwise//EN" "http://www.musicxml.org/dtds/partwise.dtd">\n'
    return lines[0] + doctype + b"".join(lines[1:])
