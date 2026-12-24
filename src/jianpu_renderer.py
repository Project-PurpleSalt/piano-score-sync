"""SVG/HTML Jianpu renderer for both A4 paginated PDF and 1920px scrolling highlight strip."""

from __future__ import annotations

import base64
import html
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request

from PIL import Image

from .musicxml_parser import NoteEvent, ParsedScore

ALTER_MAP = {-1: "♭", 1: "♯", 0: ""}


def find_browser() -> str:
    """Locate Chrome or Edge executable on Windows/macOS/Linux."""
    candidates = [
        shutil.which("chrome"),
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("msedge"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]
    for c in candidates:
        if c and Path(c).exists():
            return str(c)
    raise FileNotFoundError("Chrome or Edge executable not found. Please install Google Chrome or Microsoft Edge.")


def _ws_connect(ws_url: str) -> socket.socket:
    rest = ws_url[5:]
    host_port, path = rest.split("/", 1)
    host, port = host_port.split(":")
    sock = socket.create_connection((host, int(port)), timeout=30)
    key = base64.b64encode(os.urandom(16)).decode()
    req = (
        f"GET /{path} HTTP/1.1\r\n"
        f"Host: {host_port}\r\n"
        f"Upgrade: websocket\r\n"
        f"Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\n"
        f"Sec-WebSocket-Version: 13\r\n\r\n"
    )
    sock.sendall(req.encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        buf += sock.recv(4096)
    return sock


def _ws_send(sock: socket.socket, text: str) -> None:
    data = text.encode("utf-8")
    mask = os.urandom(4)
    header = bytearray([0x81])
    n = len(data)
    if n < 126:
        header.append(0x80 | n)
    elif n < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", n))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", n))
    header.extend(mask)
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
    sock.sendall(bytes(header) + masked)


def _ws_recv(sock: socket.socket) -> str:
    def read_exact(n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = sock.recv(n - len(buf))
            if not chunk:
                raise EOFError("WebSocket closed")
            buf.extend(chunk)
        return bytes(buf)

    while True:
        b1, b2 = read_exact(2)
        opcode = b1 & 0x0F
        masked = b2 & 0x80
        length = b2 & 0x7F
        if length == 126:
            length = struct.unpack("!H", read_exact(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", read_exact(8))[0]
        if masked:
            mask = read_exact(4)
            payload = bytes(b ^ mask[i % 4] for i, b in enumerate(read_exact(length)))
        else:
            payload = read_exact(length)
        if opcode == 0x8:
            raise EOFError("WebSocket close frame")
        if opcode in (0x1, 0x0):
            return payload.decode("utf-8")


def _cdp_call(sock: socket.socket, msg_id: int, method: str, params: dict | None = None) -> dict:
    _ws_send(sock, json.dumps({"id": msg_id, "method": method, "params": params or {}}))
    while True:
        resp = json.loads(_ws_recv(sock))
        if resp.get("id") == msg_id:
            if "error" in resp:
                raise RuntimeError(f"CDP error: {resp['error']}")
            return resp.get("result", {})


def _render_note_svg(x: float, base_y: float, note: NoteEvent, scale: float = 1.0):
    """Draw a note, chord, rest, or grace note as SVG primitives.

    Returns: (svg_parts, highlight_boxes, pitch_positions_map)
    """
    parts: list[str] = []
    boxes: list[dict] = []
    pitch_pos: dict[tuple[int, int, int], tuple[float, float, int]] = {}

    if note.is_grace:
        underlines = 2
    elif note.note_type == 8:
        underlines = 1
    elif note.note_type == 16:
        underlines = 2
    elif note.note_type >= 32:
        underlines = 3
    else:
        underlines = 0

    if note.is_rest:
        parts.append(f'<text x="{x:.1f}" y="{base_y:.1f}" class="jp-digit" text-anchor="middle">0</text>')
        if note.dots:
            parts.append(f'<circle cx="{x + 9 * scale:.1f}" cy="{base_y - 5 * scale:.1f}" r="{1.6 * scale:.1f}" fill="#111"/>')
        if note.note_type == 2:
            parts.append(f'<text x="{x + 20 * scale:.1f}" y="{base_y:.1f}" class="jp-digit" text-anchor="middle">0</text>')
        elif note.note_type == 1:
            for k in (1, 2, 3):
                parts.append(f'<text x="{x + 20 * k * scale:.1f}" y="{base_y:.1f}" class="jp-digit" text-anchor="middle">0</text>')
        for u in range(underlines):
            uy = base_y + (5 + u * 4) * scale
            parts.append(f'<line x1="{x - 7 * scale:.1f}" y1="{uy:.1f}" x2="{x + 7 * scale:.1f}" y2="{uy:.1f}" stroke="#111" stroke-width="{1.2 * scale:.1f}"/>')
        return parts, boxes, pitch_pos

    elems = sorted(note.elems, key=lambda e: (e.octave, e.step))
    if not elems:
        return parts, boxes, pitch_pos

    if note.is_grace:
        e = elems[0]
        alt = ALTER_MAP.get(e.alter, "")
        gy = base_y - 10 * scale
        gx = x - 9 * scale
        if alt:
            parts.append(f'<text x="{gx - 5.2 * scale:.1f}" y="{gy - 3 * scale:.1f}" class="jp-grace-alt" text-anchor="middle">{alt}</text>')
        parts.append(f'<text x="{gx:.1f}" y="{gy:.1f}" class="jp-grace" text-anchor="middle">{e.step}</text>')
        oct_diff = e.octave - 4
        if oct_diff < 0:
            for d in range(-oct_diff):
                parts.append(f'<circle cx="{gx:.1f}" cy="{gy + (3 + d * 3) * scale:.1f}" r="{1.0 * scale:.1f}" fill="#111"/>')
        elif oct_diff > 0:
            for d in range(oct_diff):
                parts.append(f'<circle cx="{gx:.1f}" cy="{gy - (9 + d * 3) * scale:.1f}" r="{1.0 * scale:.1f}" fill="#111"/>')
        for u in range(2):
            uy = gy + (3 + max(0, -oct_diff) * 3 + u * 2.6) * scale
            parts.append(f'<line x1="{gx - 4.5 * scale:.1f}" y1="{uy:.1f}" x2="{gx + 4.5 * scale:.1f}" y2="{uy:.1f}" stroke="#111" stroke-width="{0.9 * scale:.1f}"/>')
        boxes.append({"x0": gx - 7 * scale, "y0": gy - 12 * scale, "x1": gx + 7 * scale, "y1": gy + 3 * scale})
        return parts, boxes, pitch_pos

    step_y = 20.5 * scale
    lowest_dot_y = base_y + 2 * scale
    for idx, e in enumerate(elems):
        cy = base_y - idx * step_y
        alt = ALTER_MAP.get(e.alter, "")
        oct_diff = e.octave - 4
        if alt:
            parts.append(f'<text x="{x - 7.5 * scale:.1f}" y="{cy - 3.5 * scale:.1f}" class="jp-alt" text-anchor="middle">{alt}</text>')
        parts.append(f'<text x="{x:.1f}" y="{cy:.1f}" class="jp-digit" text-anchor="middle">{e.step}</text>')
        if idx == 0 and note.dots:
            parts.append(f'<circle cx="{x + 8.5 * scale:.1f}" cy="{cy - 4.5 * scale:.1f}" r="{1.55 * scale:.1f}" fill="#111"/>')
        if oct_diff > 0:
            for d in range(oct_diff):
                dy = cy - (14.0 + d * 4.0) * scale
                parts.append(f'<circle cx="{x:.1f}" cy="{dy:.1f}" r="{1.4 * scale:.1f}" fill="#111"/>')
        elif oct_diff < 0:
            for d in range(-oct_diff):
                dy = cy + (4.2 + d * 4.0) * scale
                parts.append(f'<circle cx="{x:.1f}" cy="{dy:.1f}" r="{1.4 * scale:.1f}" fill="#111"/>')
                if idx == 0:
                    lowest_dot_y = max(lowest_dot_y, dy + 2.2 * scale)
        pitch_pos[(e.step, e.octave, e.alter)] = (x, cy, oct_diff)
        bx_l = x - (12.5 if alt else 8.2) * scale
        bx_r = x + 8.2 * scale
        boxes.append({"x0": bx_l, "y0": cy - 14.0 * scale, "x1": bx_r, "y1": cy + 3.5 * scale})

    for u in range(underlines):
        uy = lowest_dot_y + (3.2 + u * 3.8) * scale
        parts.append(f'<line x1="{x - 7.2 * scale:.1f}" y1="{uy:.1f}" x2="{x + 7.2 * scale:.1f}" y2="{uy:.1f}" stroke="#111" stroke-width="{1.15 * scale:.1f}"/>')

    # Duration extension dashes for half / whole notes
    dash_count = 1 if note.note_type == 2 else (3 if note.note_type == 1 else 0)
    for dk in range(1, dash_count + 1):
        dx0 = x + (14 + (dk - 1) * 26) * scale
        dx1 = dx0 + 13 * scale
        parts.append(f'<line x1="{dx0:.1f}" y1="{base_y - 5 * scale:.1f}" x2="{dx1:.1f}" y2="{base_y - 5 * scale:.1f}" stroke="#111" stroke-width="{1.55 * scale:.1f}"/>')

    return parts, boxes, pitch_pos


def export_jianpu_pdf(score: ParsedScore, out_pdf: str | Path, measures_per_line: int = 3, lines_per_page: int = 6) -> Path:
    """Export a clean A4 paginated two-hand Jianpu PDF."""
    out_pdf = Path(out_pdf)
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    systems = [score.measures[i : i + measures_per_line] for i in range(0, len(score.measures), measures_per_line)]
    pages = [systems[i : i + lines_per_page] for i in range(0, len(systems), lines_per_page)]

    page_w, page_h, margin_x = 794, 1122, 46
    usable_w = page_w - 2 * margin_x
    html_pages = []
    title_esc = html.escape(score.title)
    composer_esc = html.escape(score.composer or "Unknown")

    for p_idx, page_systems in enumerate(pages):
        svgs = []
        if p_idx == 0:
            svgs.append(f'<text x="{page_w / 2:.1f}" y="58" class="title" text-anchor="middle">{title_esc}</text>')
            svgs.append(f'<text x="{margin_x}" y="86" class="meta">{score.key_label}   {score.beats}/{score.beat_type}   ♩ = {int(round(score.tempo_bpm))}</text>')
            svgs.append(f'<text x="{page_w - margin_x}" y="86" class="credits" text-anchor="end">{composer_esc}</text>')
            y_cursor = 132.0
        else:
            y_cursor = 64.0

        sys_spacing = min((page_h - y_cursor - 46) / max(len(page_systems), 1), 168.0)
        for s_idx, sys_measures in enumerate(page_systems):
            sy = y_cursor + s_idx * sys_spacing
            rh_y, lh_y = sy + 24, sy + 90
            m_w = usable_w / measures_per_line
            svgs.append(f'<text x="{margin_x - 4:.1f}" y="{rh_y - 26:.1f}" class="mnum" text-anchor="end">{sys_measures[0].number}</text>')
            mid_y = (rh_y + lh_y) / 2.0
            svgs.append(f'<path d="M {margin_x - 6:.1f} {rh_y - 16:.1f} C {margin_x - 16:.1f} {rh_y + 10:.1f}, {margin_x - 10:.1f} {mid_y - 4:.1f}, {margin_x - 18:.1f} {mid_y:.1f} C {margin_x - 10:.1f} {mid_y + 4:.1f}, {margin_x - 16:.1f} {lh_y - 10:.1f}, {margin_x - 6:.1f} {lh_y + 14:.1f}" fill="none" stroke="#111" stroke-width="1.6"/>')
            svgs.append(f'<line x1="{margin_x:.1f}" y1="{rh_y - 16:.1f}" x2="{margin_x:.1f}" y2="{lh_y + 14:.1f}" stroke="#111" stroke-width="1.2"/>')

            last_pos = {1: {}, 2: {}}
            for mi, m in enumerate(sys_measures):
                mx0 = margin_x + mi * m_w
                mx1 = mx0 + m_w
                has_grace = any(n.is_grace and n.tick == 0 for n in m.notes)
                pad_l = 24.0 if has_grace else 16.0
                span = m_w - pad_l - 14.0
                for staff_id, base_y in ((1, rh_y), (2, lh_y)):
                    s_notes = sorted([n for n in m.notes if n.staff == staff_id], key=lambda n: (n.tick, 0 if n.is_grace else 1))
                    for n in s_notes:
                        nx = mx0 + pad_l + (n.tick / max(m.ticks, 1)) * span
                        parts, _, ppos = _render_note_svg(nx, base_y, n, scale=1.0)
                        svgs.extend(parts)
                        for e in n.elems:
                            pkey = (e.step, e.octave, e.alter)
                            if e.tie_stop and pkey in ppos:
                                cx2, cy2, od2 = ppos[pkey]
                                arc_y2 = cy2 - 14.5 - max(0, od2) * 4.0
                                if pkey in last_pos[staff_id]:
                                    cx1, cy1, od1 = last_pos[staff_id][pkey]
                                    arc_y1 = cy1 - 14.5 - max(0, od1) * 4.0
                                    svgs.append(f'<path d="M {cx1 + 3:.1f} {arc_y1:.1f} Q {(cx1 + cx2) / 2:.1f} {min(arc_y1, arc_y2) - 8.5:.1f} {cx2 - 3:.1f} {arc_y2:.1f}" fill="none" stroke="#111" stroke-width="1.35"/>')
                                else:
                                    svgs.append(f'<path d="M {mx0 + 2:.1f} {arc_y2 - 5:.1f} Q {(mx0 + cx2) / 2:.1f} {arc_y2 - 9:.1f} {cx2 - 3:.1f} {arc_y2:.1f}" fill="none" stroke="#111" stroke-width="1.35"/>')
                        for pkey, val in ppos.items():
                            last_pos[staff_id][pkey] = val

                if m.number == score.measures[-1].number:
                    svgs.append(f'<line x1="{mx1 - 4:.1f}" y1="{rh_y - 16:.1f}" x2="{mx1 - 4:.1f}" y2="{lh_y + 14:.1f}" stroke="#111" stroke-width="1.2"/>')
                    svgs.append(f'<line x1="{mx1:.1f}" y1="{rh_y - 16:.1f}" x2="{mx1:.1f}" y2="{lh_y + 14:.1f}" stroke="#111" stroke-width="2.6"/>')
                else:
                    svgs.append(f'<line x1="{mx1:.1f}" y1="{rh_y - 16:.1f}" x2="{mx1:.1f}" y2="{lh_y + 14:.1f}" stroke="#111" stroke-width="1.1"/>')

        svgs.append(f'<text x="{page_w / 2:.1f}" y="{page_h - 22}" class="footer" text-anchor="middle">{p_idx + 1} / {len(pages)}</text>')
        html_pages.append(f'<div class="page"><svg width="{page_w}" height="{page_h}" viewBox="0 0 {page_w} {page_h}" xmlns="http://www.w3.org/2000/svg">{"".join(svgs)}</svg></div>')

    doc = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>{title_esc}</title><style>
@page {{ size: A4; margin: 0; }} * {{ box-sizing: border-box; }}
body {{ margin: 0; background: #fff; font-family: "Microsoft YaHei", "PingFang SC", sans-serif; }}
.page {{ width: 794px; height: 1122px; page-break-after: always; overflow: hidden; }}
.page:last-child {{ page-break-after: auto; }}
.title {{ font-size: 26px; font-weight: 700; fill: #111; font-family: "Times New Roman", serif; }}
.meta {{ font-size: 13px; font-weight: 600; fill: #222; }}
.credits {{ font-size: 11.5px; fill: #444; }}
.mnum {{ font-size: 10px; fill: #666; font-family: Arial, sans-serif; }}
.jp-digit {{ font-size: 14px; font-weight: 700; fill: #111; font-family: "Times New Roman", Arial, sans-serif; }}
.jp-alt {{ font-size: 9.5px; font-weight: 600; fill: #111; font-family: "Segoe UI Symbol", Arial, sans-serif; }}
.jp-grace {{ font-size: 10px; font-weight: 700; fill: #111; font-family: "Times New Roman", Arial, sans-serif; }}
.jp-grace-alt {{ font-size: 8px; fill: #111; }}
.footer {{ font-size: 11px; fill: #666; }}
</style></head><body>{"".join(html_pages)}</body></html>"""

    browser = find_browser()
    with tempfile.TemporaryDirectory(prefix="pss_pdf_") as tmpdir:
        tmp = Path(tmpdir)
        html_path = tmp / "score.html"
        profile_dir = tmp / "profile"
        html_path.write_text(doc, encoding="utf-8")
        port = 9331
        proc = subprocess.Popen(
            [browser, "--headless=new", "--disable-gpu", f"--remote-debugging-port={port}", f"--user-data-dir={profile_dir}", html_path.as_uri()],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            ws_url = None
            for _ in range(30):
                try:
                    targets = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=2).read())
                    ws_url = next((t["webSocketDebuggerUrl"] for t in targets if t.get("type") == "page" and "score.html" in t.get("url", "")), None)
                    if ws_url:
                        break
                except Exception:
                    pass
                time.sleep(0.3)
            sock = _ws_connect(ws_url)
            time.sleep(0.6)
            res = _cdp_call(sock, 1, "Page.printToPDF", {"printBackground": True, "preferCSSPageSize": True, "marginTop": 0, "marginBottom": 0, "marginLeft": 0, "marginRight": 0})
            out_pdf.write_bytes(base64.b64decode(res["data"]))
            sock.close()
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()
    return out_pdf


def build_jianpu_strip(score: ParsedScore, width: int = 1920, measures_per_line: int = 3, line_h: int = 340) -> tuple[Image.Image, dict]:
    """Render a tall 1920px-wide Jianpu strip image plus exact highlight/scroll metadata."""
    scale = 1.65
    margin_x = 96
    usable_w = width - 2 * margin_x
    systems = [score.measures[i : i + measures_per_line] for i in range(0, len(score.measures), measures_per_line)]
    total_h = max(line_h, len(systems) * line_h)

    svgs: list[str] = []
    line_centers: list[float] = []
    keyframes: list[list] = []
    highlights: list[dict] = []

    for li, sys_measures in enumerate(systems):
        sy = li * line_h
        rh_y, lh_y = sy + 124.0, sy + 244.0
        line_centers.append(sy + line_h * 0.5)
        m_w = usable_w / measures_per_line

        svgs.append(f'<text x="{margin_x - 10:.1f}" y="{rh_y - 52:.1f}" class="mnum" text-anchor="end">{sys_measures[0].number}</text>')
        if li == 0:
            header = html.escape(f"{score.title}   |   {score.key_label}  {score.beats}/{score.beat_type}   ♩ = {int(round(score.tempo_bpm))}   |   左手蓝 · 右手红")
            svgs.append(f'<text x="{margin_x:.1f}" y="{sy + 42:.1f}" class="meta">{header}</text>')

        mid_y = (rh_y + lh_y) / 2.0
        svgs.append(f'<path d="M {margin_x - 10:.1f} {rh_y - 34:.1f} C {margin_x - 28:.1f} {rh_y + 12:.1f}, {margin_x - 16:.1f} {mid_y - 8:.1f}, {margin_x - 32:.1f} {mid_y:.1f} C {margin_x - 16:.1f} {mid_y + 8:.1f}, {margin_x - 28:.1f} {lh_y - 12:.1f}, {margin_x - 10:.1f} {lh_y + 30:.1f}" fill="none" stroke="#111" stroke-width="2.6"/>')
        svgs.append(f'<line x1="{margin_x:.1f}" y1="{rh_y - 34:.1f}" x2="{margin_x:.1f}" y2="{lh_y + 30:.1f}" stroke="#111" stroke-width="2.0"/>')

        last_pos = {1: {}, 2: {}}
        for mi_local, m in enumerate(sys_measures):
            mx0 = margin_x + mi_local * m_w
            mx1 = mx0 + m_w
            has_grace = any(n.is_grace and n.tick == 0 for n in m.notes)
            pad_l = 48.0 if has_grace else 34.0
            span = m_w - pad_l - 28.0
            sec_per_tick = m.duration_s / max(m.ticks, 1)

            anchors = {0: mx0 + pad_l}
            for staff_id, base_y in ((1, rh_y), (2, lh_y)):
                hand = 0 if staff_id == 1 else 1  # 0=Right (red), 1=Left (blue)
                s_notes = sorted([n for n in m.notes if n.staff == staff_id], key=lambda n: (n.tick, 0 if n.is_grace else 1))
                for n in s_notes:
                    nx = mx0 + pad_l + (n.tick / max(m.ticks, 1)) * span
                    parts, boxes, ppos = _render_note_svg(nx, base_y, n, scale=scale)
                    svgs.extend(parts)
                    for e in n.elems:
                        pkey = (e.step, e.octave, e.alter)
                        if e.tie_stop and pkey in ppos:
                            cx2, cy2, od2 = ppos[pkey]
                            arc_y2 = cy2 - 25.0 - max(0, od2) * 6.6
                            if pkey in last_pos[staff_id]:
                                cx1, cy1, od1 = last_pos[staff_id][pkey]
                                arc_y1 = cy1 - 25.0 - max(0, od1) * 6.6
                                svgs.append(f'<path d="M {cx1 + 5:.1f} {arc_y1:.1f} Q {(cx1 + cx2) / 2:.1f} {min(arc_y1, arc_y2) - 14:.1f} {cx2 - 5:.1f} {arc_y2:.1f}" fill="none" stroke="#111" stroke-width="2.2"/>')
                            else:
                                svgs.append(f'<path d="M {mx0 + 4:.1f} {arc_y2 - 8:.1f} Q {(mx0 + cx2) / 2:.1f} {arc_y2 - 14:.1f} {cx2 - 5:.1f} {arc_y2:.1f}" fill="none" stroke="#111" stroke-width="2.2"/>')
                    for pkey, val in ppos.items():
                        last_pos[staff_id][pkey] = val

                    if not n.is_rest and boxes:
                        st_s = m.start_time_s + n.tick * sec_per_tick
                        dur_s = (0.11 if n.is_grace else n.duration * sec_per_tick)
                        highlights.append({
                            "st": round(st_s, 4),
                            "en": round(st_s + dur_s, 4),
                            "hand": hand,
                            "held": any(e.tie_stop for e in n.elems),
                            "boxes": boxes,
                        })
                    if n.tick not in anchors:
                        anchors[n.tick] = nx

            for nt in sorted(anchors.keys()):
                keyframes.append([round(m.start_time_s + nt * sec_per_tick, 4), li, round(anchors[nt], 2)])
            keyframes.append([round(m.start_time_s + m.duration_s - 0.002, 4), li, round(mx1 - 10.0, 2)])

            if m.number == score.measures[-1].number:
                svgs.append(f'<line x1="{mx1 - 8:.1f}" y1="{rh_y - 34:.1f}" x2="{mx1 - 8:.1f}" y2="{lh_y + 30:.1f}" stroke="#111" stroke-width="2.0"/>')
                svgs.append(f'<line x1="{mx1:.1f}" y1="{rh_y - 34:.1f}" x2="{mx1:.1f}" y2="{lh_y + 30:.1f}" stroke="#111" stroke-width="4.4"/>')
            else:
                svgs.append(f'<line x1="{mx1:.1f}" y1="{rh_y - 34:.1f}" x2="{mx1:.1f}" y2="{lh_y + 30:.1f}" stroke="#111" stroke-width="1.9"/>')

    doc = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><style>
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
body {{ background: #fff; width: {width}px; height: {total_h}px; overflow: hidden; font-family: "Microsoft YaHei", sans-serif; }}
.meta {{ font-size: 20px; font-weight: 600; fill: #333; }}
.mnum {{ font-size: 18px; fill: #666; font-family: Arial, sans-serif; }}
.jp-digit {{ font-size: 26px; font-weight: 700; fill: #111; font-family: "Times New Roman", Arial, sans-serif; }}
.jp-alt {{ font-size: 17px; font-weight: 700; fill: #111; font-family: "Segoe UI Symbol", Arial, sans-serif; }}
.jp-grace {{ font-size: 16px; font-weight: 700; fill: #111; font-family: "Times New Roman", Arial, sans-serif; }}
.jp-grace-alt {{ font-size: 12px; font-weight: 700; fill: #111; }}
</style></head><body><svg width="{width}" height="{total_h}" viewBox="0 0 {width} {total_h}" xmlns="http://www.w3.org/2000/svg"><rect width="{width}" height="{total_h}" fill="#fff"/>{"".join(svgs)}</svg></body></html>"""

    browser = find_browser()
    strip = Image.new("RGB", (width, total_h), (255, 255, 255))
    with tempfile.TemporaryDirectory(prefix="pss_strip_") as tmpdir:
        tmp = Path(tmpdir)
        html_path = tmp / "strip.html"
        profile_dir = tmp / "profile"
        html_path.write_text(doc, encoding="utf-8")
        port = 9332
        proc = subprocess.Popen(
            [browser, "--headless=new", "--disable-gpu", f"--remote-debugging-port={port}", f"--user-data-dir={profile_dir}", f"--window-size={width},1000", html_path.as_uri()],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            ws_url = None
            for _ in range(30):
                try:
                    targets = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=2).read())
                    ws_url = next((t["webSocketDebuggerUrl"] for t in targets if t.get("type") == "page" and "strip.html" in t.get("url", "")), None)
                    if ws_url:
                        break
                except Exception:
                    pass
                time.sleep(0.3)
            sock = _ws_connect(ws_url)
            time.sleep(0.7)
            slice_h = 3000
            y, mid = 0, 1
            while y < total_h:
                ch = min(slice_h, total_h - y)
                cap = _cdp_call(sock, mid, "Page.captureScreenshot", {"format": "png", "captureBeyondViewport": True, "clip": {"x": 0, "y": y, "width": width, "height": ch, "scale": 1}})
                mid += 1
                sl_path = tmp / f"slice_{y}.png"
                sl_path.write_bytes(base64.b64decode(cap["data"]))
                strip.paste(Image.open(sl_path).convert("RGB"), (0, y))
                y += ch
            sock.close()
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()

    meta = {"total_h": total_h, "line_centers": line_centers, "keyframes": keyframes, "highlights": highlights}
    return strip, meta
