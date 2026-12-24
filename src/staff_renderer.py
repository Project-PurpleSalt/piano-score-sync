"""Publication-grade Five-Line Staff renderer powered by Verovio WASM (via headless Chrome CDP).

Produces:
- Multi-page A4 PDF of the engraved grand staff
- 1920px-wide scrolling PNG strip with pixel-exact notehead (x, y) coordinates,
  right-hand/left-hand staff attribution, and exact timemap timestamps for real-time highlighting.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
import subprocess
import tempfile
import time
import urllib.request

from PIL import Image

from .jianpu_renderer import _cdp_call, _ws_connect, find_browser

VEROVIO_JS_URL = "https://www.verovio.org/javascript/latest/verovio-toolkit-wasm.js"


def _build_verovio_html(xml_b64: str, mode: str, width: int = 1920) -> str:
    """Create a self-contained HTML page that renders MusicXML via Verovio WASM."""
    if mode == "pdf":
        opts = {
            "pageWidth": 2100,
            "pageHeight": 2970,
            "scale": 40,
            "adjustPageHeight": False,
            "footer": "auto",
            "header": "auto",
            "breaks": "auto",
        }
    else:
        # Wide single-page continuous vertical layout for scrolling video
        opts = {
            "pageWidth": 2600,
            "pageHeight": 60000,
            "scale": 52,
            "pageMarginTop": 40,
            "pageMarginBottom": 40,
            "pageMarginLeft": 60,
            "pageMarginRight": 60,
            "adjustPageHeight": True,
            "footer": "none",
            "header": "none",
            "breaks": "auto",
        }
    opts_json = json.dumps(opts)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{ background: #ffffff; width: {width if mode != "pdf" else "auto"}px; overflow-x: hidden; }}
  .page {{ page-break-after: always; }}
  .page:last-child {{ page-break-after: auto; }}
  svg {{ display: block; width: 100%; height: auto; }}
  @page {{ size: A4; margin: 0; }}
</style>
<script src="{VEROVIO_JS_URL}"></script>
</head>
<body>
<div id="output"></div>
<script>
window.__READY = false;
window.__ERROR = null;
window.__DATA = null;

function b64ToUtf8(b64) {{
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new TextDecoder("utf-8").decode(bytes);
}}

function start() {{
  try {{
    verovio.module.onRuntimeInitialized = function() {{
      try {{
        const tk = new verovio.toolkit();
        tk.setOptions({opts_json});
        const xmlText = b64ToUtf8("{xml_b64}");
        tk.loadData(xmlText);
        const pageCount = tk.getPageCount();
        const container = document.getElementById("output");

        if ("{mode}" === "pdf") {{
          for (let p = 1; p <= pageCount; p++) {{
            const div = document.createElement("div");
            div.className = "page";
            div.innerHTML = tk.renderToSVG(p, {{}});
            container.appendChild(div);
          }}
          window.__DATA = {{ pageCount }};
        }} else {{
          container.innerHTML = tk.renderToSVG(1, {{}});
          const svg = container.querySelector("svg");
          const sr = svg.getBoundingClientRect();

          // Map each tied-end note id via timemap? Use MEI/getElementAttr fallback!
          const timemap = tk.renderToTimemap({{ includeMeasures: true }});
          const onMap = {{}};
          const offMap = {{}};
          const measStarts = {{}};
          for (const ev of timemap) {{
            const tSec = (ev.tstamp || 0) / 1000.0;
            if (ev.measureOn && !(ev.measureOn in measStarts)) measStarts[ev.measureOn] = tSec;
            if (ev.on) {{
              for (const id of ev.on) onMap[id] = tSec;
            }}
            if (ev.off) {{
              for (const id of ev.off) offMap[id] = tSec;
            }}
          }}

          // Extract exact bounding boxes of every system (grand staff)
          const lineCenters = [];
          const sysEls = Array.from(svg.querySelectorAll("g.system"));
          for (const sys of sysEls) {{
            const staves = Array.from(sys.querySelectorAll("g.staff"));
            if (staves.length > 0) {{
              const rTop = staves[0].getBoundingClientRect();
              const rBot = staves[staves.length - 1].getBoundingClientRect();
              lineCenters.push(((rTop.top + rBot.bottom) / 2.0) - sr.top);
            }} else {{
              const r = sys.getBoundingClientRect();
              lineCenters.push(((r.top + r.bottom) / 2.0) - sr.top);
            }}
          }}

          // Extract exact notehead centers & staff attribution (staff 1 = RH/red, staff 2 = LH/blue)
          const highlights = [];
          const keyframes = [];
          for (let li = 0; li < sysEls.length; li++) {{
            const sys = sysEls[li];
            const measEls = Array.from(sys.querySelectorAll("g.measure"));
            for (const mEl of measEls) {{
              const mr = mEl.getBoundingClientRect();
              const mid = mEl.getAttribute("id");
              const mt0 = (mid && mid in measStarts) ? measStarts[mid] : null;
              if (mt0 !== null) {{
                keyframes.push([mt0, li, mr.left - sr.left + 8]);
              }}
              const staves = Array.from(mEl.querySelectorAll("g.staff"));
              for (let si = 0; si < staves.length; si++) {{
                const stEl = staves[si];
                const staffN = parseInt(stEl.getAttribute("data-n") || String(si + 1), 10);
                const hand = (staffN === 1) ? 0 : 1; // 0=Right (red), 1=Left (blue)
                const noteEls = Array.from(stEl.querySelectorAll("g.note"));
                for (const nEl of noteEls) {{
                  const nid = nEl.getAttribute("id");
                  if (!nid) continue;
                  const nh = nEl.querySelector("g.notehead") || nEl;
                  const nr = nh.getBoundingClientRect();
                  const cx = (nr.left + nr.right) / 2.0 - sr.left;
                  const cy = (nr.top + nr.bottom) / 2.0 - sr.top;
                  const nw = Math.max(18, nr.width + 10);
                  const nhh = Math.max(14, nr.height + 8);
                  const st_s = (nid in onMap) ? onMap[nid] : null;
                  const en_s = (nid in offMap) ? offMap[nid] : null;
                  if (st_s !== null) {{
                    const endT = (en_s !== null && en_s > st_s) ? en_s : (st_s + 0.35);
                    highlights.push({{
                      st: Number(st_s.toFixed(4)),
                      en: Number(endT.toFixed(4)),
                      hand,
                      held: false,
                      boxes: [{{ x0: cx - nw / 2, y0: cy - nhh / 2, x1: cx + nw / 2, y1: cy + nhh / 2 }}],
                      ellipse: true,
                    }});
                    keyframes.push([Number(st_s.toFixed(4)), li, Number(cx.toFixed(2))]);
                  }}
                }}
              }}
            }}
          }}

          // Deduplicate & sort keyframes by time
          keyframes.sort((a, b) => a[0] - b[0]);
          const uniqKf = [];
          for (const kf of keyframes) {{
            if (uniqKf.length === 0 || kf[0] - uniqKf[uniqKf.length - 1][0] > 0.015) {{
              uniqKf.push(kf);
            }}
          }}

          window.__DATA = {{
            totalW: Math.ceil(sr.width),
            totalH: Math.ceil(sr.height),
            line_centers: lineCenters,
            keyframes: uniqKf,
            highlights: highlights,
            timemapCount: timemap.length,
          }};
        }}
        window.__READY = true;
      }} catch (e) {{
        window.__ERROR = String(e && e.stack ? e.stack : e);
      }}
    }};
  }} catch (e) {{
    window.__ERROR = String(e && e.stack ? e.stack : e);
  }}
}}

if (typeof verovio !== "undefined") {{
  start();
}} else {{
  window.addEventListener("load", start);
}}
</script>
</body>
</html>"""


def _run_verovio(xml_bytes: bytes, mode: str, width: int = 1920, out_pdf: Path | None = None):
    browser = find_browser()
    xml_b64 = base64.b64encode(xml_bytes).decode("ascii")
    doc = _build_verovio_html(xml_b64, mode=mode, width=width)

    with tempfile.TemporaryDirectory(prefix="pss_vrv_") as tmpdir:
        tmp = Path(tmpdir)
        html_path = tmp / "verovio.html"
        profile_dir = tmp / "profile"
        html_path.write_text(doc, encoding="utf-8")
        port = 9341 if mode == "pdf" else 9342
        proc = subprocess.Popen(
            [
                browser, "--headless=new", "--disable-gpu",
                f"--remote-debugging-port={port}",
                f"--user-data-dir={profile_dir}",
                f"--window-size={width if mode != 'pdf' else 1200},1000",
                html_path.as_uri(),
            ],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            ws_url = None
            for _ in range(40):
                try:
                    targets = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=2).read())
                    ws_url = next((t["webSocketDebuggerUrl"] for t in targets if t.get("type") == "page" and "verovio.html" in t.get("url", "")), None)
                    if ws_url:
                        break
                except Exception:
                    pass
                time.sleep(0.3)
            if not ws_url:
                raise RuntimeError("Could not connect to headless browser for Verovio rendering.")

            sock = _ws_connect(ws_url)
            msg_id = 1
            ready = False
            for _ in range(80):
                r = _cdp_call(sock, msg_id, "Runtime.evaluate", {"expression": "JSON.stringify({ready: window.__READY, err: window.__ERROR})", "returnByValue": True})
                msg_id += 1
                st = json.loads(r.get("result", {}).get("value", "{}"))
                if st.get("err"):
                    raise RuntimeError(f"Verovio error: {st['err']}")
                if st.get("ready"):
                    ready = True
                    break
                time.sleep(0.4)
            if not ready:
                raise RuntimeError("Verovio timed out loading WASM or rendering MusicXML (check network access to verovio.org).")

            if mode == "pdf":
                assert out_pdf is not None
                out_pdf.parent.mkdir(parents=True, exist_ok=True)
                res = _cdp_call(sock, msg_id, "Page.printToPDF", {"printBackground": True, "preferCSSPageSize": True, "marginTop": 0, "marginBottom": 0, "marginLeft": 0, "marginRight": 0})
                out_pdf.write_bytes(base64.b64decode(res["data"]))
                sock.close()
                return out_pdf

            data_res = _cdp_call(sock, msg_id, "Runtime.evaluate", {"expression": "JSON.stringify(window.__DATA)", "returnByValue": True})
            msg_id += 1
            meta = json.loads(data_res["result"]["value"])
            total_w, total_h = meta["totalW"], meta["totalH"]
            strip = Image.new("RGB", (width, total_h), (255, 255, 255))
            slice_h = 3000
            y = 0
            while y < total_h:
                ch = min(slice_h, total_h - y)
                cap = _cdp_call(sock, msg_id, "Page.captureScreenshot", {"format": "png", "captureBeyondViewport": True, "clip": {"x": 0, "y": y, "width": width, "height": ch, "scale": 1}})
                msg_id += 1
                sl_path = tmp / f"slice_{y}.png"
                sl_path.write_bytes(base64.b64decode(cap["data"]))
                strip.paste(Image.open(sl_path).convert("RGB"), (0, y))
                y += ch
            sock.close()
            return strip, meta
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()


def export_staff_pdf(xml_bytes: bytes, out_pdf: str | Path) -> Path:
    """Export a publication-grade Five-Line Staff A4 PDF using Verovio."""
    return _run_verovio(xml_bytes, mode="pdf", out_pdf=Path(out_pdf))


def build_staff_strip(xml_bytes: bytes, width: int = 1920) -> tuple[Image.Image, dict]:
    """Render a 1920px-wide Five-Line Staff PNG strip with exact notehead highlight coordinates."""
    return _run_verovio(xml_bytes, mode="strip", width=width)
