"""Ghép source slide thành slides.html, speaker-notes.md và SOC_Copilot_Slides.pdf.

Chỉ dùng thư viện chuẩn. PDF được in bằng Chrome/Chromium headless.

    python docs/slides/build.py            # tạo HTML, notes và PDF
    python docs/slides/build.py --no-pdf   # chỉ tạo HTML và notes

Đặt biến môi trường CHROME nếu không tìm thấy trình duyệt.
"""
from __future__ import annotations

import argparse
import html
import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "src"
OUT_HTML = HERE / "slides.html"
OUT_NOTES = HERE / "speaker-notes.md"
OUT_PDF = HERE / "SOC_Copilot_Slides.pdf"

W, H = 1920, 1080

PRINT_CSS = f"""
@page {{ size: {W}px {H}px; margin: 0; }}
html, body {{ margin: 0; padding: 0; background: #555; }}
section {{ width: {W}px; height: {H}px; position: relative; overflow: hidden;
          break-after: page; page-break-after: always; margin: 0 auto; }}
@media screen {{ section {{ margin: 0 auto 24px; }} }}
.rise {{ animation: none !important; }}
aside {{ display: none; }}
table.t {{ border-collapse: collapse; }}
table.t th {{ text-align: left; font-weight: 600; padding: 0 0 16px; }}
table.t td {{ padding: 14px 24px 14px 0; border-top: 1px solid rgba(127,127,127,.35); vertical-align: top; }}
svg.conn {{ position: absolute; left: 0; top: 0; overflow: visible; pointer-events: none; }}
"""

ARROW_RIGHT = (
    '<svg width="36" height="20" viewBox="0 0 36 20" aria-hidden="true">'
    '<path d="M0 7h22V0l14 10-14 10v-7H0z" fill="#4A5568"/></svg>'
)


def _attr(tag: str, name: str, default: str = "") -> str:
    m = re.search(rf'\b{name}="([^"]*)"', tag)
    return m.group(1) if m else default


def _head(x: float, y: float, ang: float, size: float = 18) -> str:
    a1, a2 = ang + math.radians(150), ang - math.radians(150)
    p1 = (x + size * math.cos(a1), y + size * math.sin(a1))
    p2 = (x + size * math.cos(a2), y + size * math.sin(a2))
    return f'<path d="M{x:.1f} {y:.1f}L{p1[0]:.1f} {p1[1]:.1f}L{p2[0]:.1f} {p2[1]:.1f}z" fill="#4A5568"/>'


def connector_to_svg(tag: str) -> str:
    x1, y1, x2, y2 = (float(_attr(tag, k, "0")) for k in ("x1", "y1", "x2", "y2"))
    head = _attr(tag, "head", "end")
    ang = math.atan2(y2 - y1, x2 - x1)
    parts = [f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#4A5568" stroke-width="3"/>']
    if head in ("end", "both"):
        parts.append(_head(x2, y2, ang))
    if head in ("start", "both"):
        parts.append(_head(x1, y1, ang + math.pi))
    return f'<svg class="conn" width="1" height="1">{"".join(parts)}</svg>'


def render_section(raw: str) -> tuple[str, str]:
    note = ""
    m = re.search(r"<aside>(.*?)</aside>", raw, re.S)
    if m:
        note = html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip()
    raw = re.sub(r"<x-connector\b[^>]*>\s*</x-connector>", lambda mm: connector_to_svg(mm.group(0)), raw)
    raw = re.sub(r'<x-shape\s+kind="arrow-right"\s*>\s*</x-shape>', ARROW_RIGHT, raw)
    return raw, note


def build() -> None:
    deck = json.loads((SRC / "deck.json").read_text(encoding="utf-8"))
    css = (SRC / "deck.css").read_text(encoding="utf-8")
    fonts = sorted({f["href"] for f in deck.get("faces", {}).values()})
    sections, notes = [], [f"# {deck['title']} - speaker notes\n"]
    for i, sid in enumerate(deck["order"], 1):
        body, note = render_section((SRC / "slides" / f"{sid}.html").read_text(encoding="utf-8"))
        sections.append(body)
        title = re.search(r"<h[12][^>]*>(.*?)</h[12]>", body, re.S)
        heading = html.unescape(re.sub(r"<[^>]+>", "", title.group(1))).strip() if title else sid
        notes.append(f"## {i}. {heading} (`{sid}`)\n\n{note}\n")
    links = "\n".join(f'<link rel="stylesheet" href="{html.escape(h)}">' for h in fonts)
    doc = (
        "<!doctype html>\n<html lang=\"vi\"><head><meta charset=\"utf-8\">\n"
        f"<title>{html.escape(deck['title'])}</title>\n{links}\n"
        f"<style>\n{css}\n{PRINT_CSS}</style></head><body>\n"
        + "\n".join(sections)
        + "\n</body></html>\n"
    )
    OUT_HTML.write_text(doc, encoding="utf-8")
    OUT_NOTES.write_text("\n".join(notes), encoding="utf-8")
    print(f"wrote {OUT_HTML.name} ({len(sections)} slides), {OUT_NOTES.name}")


def find_chrome() -> str | None:
    cands = [os.environ.get("CHROME"),
             "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
             "/Applications/Chromium.app/Contents/MacOS/Chromium",
             shutil.which("google-chrome"), shutil.which("chromium"), shutil.which("chromium-browser")]
    return next((c for c in cands if c and Path(c).exists()), None)


def print_pdf() -> None:
    chrome = find_chrome()
    if not chrome:
        sys.exit("Không tìm thấy Chrome/Chromium; đặt biến CHROME hoặc chạy với --no-pdf")
    subprocess.run([chrome, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                    "--virtual-time-budget=8000", f"--print-to-pdf={OUT_PDF}",
                    OUT_HTML.as_uri()], check=True, capture_output=True)
    print(f"wrote {OUT_PDF.name}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-pdf", action="store_true")
    args = ap.parse_args()
    build()
    if not args.no_pdf:
        print_pdf()
