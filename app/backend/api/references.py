"""Reference document viewer: mở tài liệu trong `source_references` của BriefResult.

Chỉ đọc file `.md` nằm trực tiếp trong `llm/corpus/` (allowlist theo tên file, không có path
traversal). Heading cấp 2 dùng nguyên heading làm `id`, khớp source ID `<file>#<anchor>` mà
`llm/retrieval.py` sinh ra, nên link `.../development.md#flow-observation` cuộn đúng đoạn.
"""
from __future__ import annotations

import html
import re
from pathlib import Path

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse

from app.backend.core.security import require_reader

router = APIRouter(prefix="/api/v1/references", tags=["references"], dependencies=[Depends(require_reader)])

CORPUS_DIR = Path(__file__).resolve().parents[3] / "llm" / "corpus"
_ANCHOR = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")

_PAGE = """<!doctype html>
<html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
:root {{ --bg:#f7f7f5; --fg:#1d1d1b; --muted:#6b6b66; --line:#deddd8; --hl:#fff4c2; --accent:#2f5bd3; }}
@media (prefers-color-scheme: dark) {{
  :root {{ --bg:#17181a; --fg:#ececea; --muted:#9a9a95; --line:#323336; --hl:#3b3420; --accent:#8aa8ff; }}
}}
body {{ background:var(--bg); color:var(--fg); font:15px/1.6 system-ui, sans-serif; margin:0; }}
main {{ max-width:760px; margin:0 auto; padding:24px 16px 64px; }}
h1 {{ font-size:22px; }} h2 {{ font-size:18px; margin-top:28px; font-family:ui-monospace, monospace; }}
h3 {{ font-size:15px; }} p, li {{ overflow-wrap:anywhere; }}
.meta {{ color:var(--muted); font-size:12px; font-family:ui-monospace, monospace; }}
section {{ border-left:3px solid transparent; padding:2px 12px; margin-left:-15px; scroll-margin-top:16px; }}
section:target {{ border-left-color:var(--accent); background:var(--hl); border-radius:4px; }}
a {{ color:var(--accent); }}
</style></head>
<body><main>
<p class="meta">Tài liệu tham chiếu · llm/corpus/{name}</p>
{body}
</main></body></html>"""


def _render(markdown: str) -> str:
    """Markdown tối thiểu của corpus: heading, đoạn văn, bullet. Mọi text đều được escape."""
    out: list[str] = []
    in_list = False
    in_section = False
    para: list[str] = []

    def flush_para() -> None:
        if para:
            out.append("<p>" + html.escape(" ".join(para)) + "</p>")
            para.clear()

    def close_list() -> None:
        nonlocal in_list
        if in_list:
            out.append("</ul>")
            in_list = False

    for line in markdown.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            flush_para()
            close_list()
            level = len(stripped) - len(stripped.lstrip("#"))
            text = stripped[level:].strip()
            if level == 2:
                if in_section:
                    out.append("</section>")
                anchor = text if _ANCHOR.fullmatch(text) else ""
                out.append(f'<section id="{html.escape(anchor)}">' if anchor else "<section>")
                in_section = True
            tag = f"h{min(max(level, 1), 6)}"
            out.append(f"<{tag}>{html.escape(text)}</{tag}>")
        elif stripped.startswith("- "):
            flush_para()
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append("<li>" + html.escape(stripped[2:]) + "</li>")
        elif not stripped:
            flush_para()
            close_list()
        else:
            close_list()
            para.append(stripped)
    flush_para()
    close_list()
    if in_section:
        out.append("</section>")
    return "\n".join(out)


def _available() -> dict[str, Path]:
    if not CORPUS_DIR.is_dir():
        return {}
    return {p.name: p for p in CORPUS_DIR.iterdir() if p.is_file() and p.suffix == ".md"}


@router.get("/{name:path}", response_class=HTMLResponse)
def get_reference(name: str) -> HTMLResponse:
    path = _available().get(name)
    if path is None:
        body = (
            "<h1>Không tìm thấy tài liệu</h1>"
            f"<p>Tài liệu <code>{html.escape(name)}</code> không có trong corpus đang triển khai "
            "(<code>llm/corpus/</code>). Source ID này có thể đến từ brief mock hoặc corpus khác.</p>"
        )
        return HTMLResponse(_PAGE.format(title="Không tìm thấy tài liệu", name=html.escape(name), body=body), status_code=404)
    body = _render(path.read_text(encoding="utf-8"))
    return HTMLResponse(_PAGE.format(title=html.escape(name), name=html.escape(name), body=body))
