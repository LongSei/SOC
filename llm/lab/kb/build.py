"""Dựng KB cho RAG lab (llm/lab/README.md) từ nguồn ghim sha256.

CLI: ``python -m llm.lab.kb.build --cache-dir DIR --output PATH``

- Nguồn tải về (NIST SP 800-61r3, ATT&CK STIX 20.1, Zeek Conn::Info 9.0.2) ghim trong ``sources.lock.json``.
  File gốc chỉ nằm trong --cache-dir; tải khi thiếu, kiểm sha256, từ chối nếu lệch hoặc bị chuyển hướng sang host khác.
- Nguồn trong repo: ``data/reports/unsw-nb15-audit-v1/feature_inventory.csv`` (mô tả cột),
  ``llm/lab/kb/train-quantiles.json`` (bins train), ``category_map.json``, ``observation_techniques.json``.
- Không đọc nhãn/attack_cat/record_id của event. Card category là diễn giải riêng của dự án theo paper dataset.
- Output tất định: card/edge sắp xếp, JSON sort_keys, có ``kb_sha256`` tính trên nội dung (không gồm chính nó).
"""
from __future__ import annotations

import argparse
import csv
from html.parser import HTMLParser
import hashlib
import json
import os
from pathlib import Path
import re
import urllib.request
from urllib.parse import urlparse

KB_VERSION = "rag-lab-kb-v1"
KB_DIR = Path(__file__).resolve().parent
REPO_ROOT = KB_DIR.parents[2]
LOCK_PATH = KB_DIR / "sources.lock.json"
CATEGORY_MAP_PATH = KB_DIR / "category_map.json"
OBSERVATION_MAP_PATH = KB_DIR / "observation_techniques.json"
# Tùy chọn (protocol v5, cờ --edges-v2): bảng cạnh v2 chỉ vào khóa ``edges_v2`` của KB; card/graph mặc định không đổi.
OBSERVATION_MAP_V2_REL = "llm/lab/kb/observation_techniques.v2.json"
FEATURE_CARD_VERSIONS = ("v1", "v2")
QUANTILES_PATH = KB_DIR / "train-quantiles.json"
INVENTORY_REL = "data/reports/unsw-nb15-audit-v1/feature_inventory.csv"

DOWNLOAD_TIMEOUT_S = 60
MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024
USER_AGENT = "soc-rag-lab-kb-builder/1"

PHASES = ("detection_analysis", "containment", "eradication_recovery", "post_incident", "preparation")
UNSW_CATEGORIES = ("Analysis", "Backdoor", "DoS", "Exploits", "Fuzzers", "Generic", "Reconnaissance",
                   "Shellcode", "Worms")
CONFIDENCE = {"strong", "moderate", "weak"}

# Nhãn quan sát của profiler và các cột mà luật trong bảng README dùng (feature -> observation: evidence_for).
OBSERVATION_FEATURES = {
    "no_response": ("dbytes", "dpkts"),
    "short_flow": ("dur",),
    "single_packet_probe": ("spkts", "dbytes"),
    "large_upload": ("sbytes", "dbytes"),
    "large_download": ("dbytes", "sbytes"),
    "high_rate_source": ("sload",),
    "repeated_service_connections": ("ct_srv_src",),
    "fanout_same_source": ("ct_src_ltm", "ct_src_dport_ltm"),
    "repeated_dst_connections": ("ct_dst_ltm", "ct_dst_src_ltm"),
    "ttl_anomaly": ("sttl", "dttl"),
    "incomplete_handshake": ("state", "dpkts"),
    "http_activity": ("service", "trans_depth", "ct_flw_http_mthd"),
    "http_large_body": ("res_bdy_len",),
    "ftp_activity": ("service", "ct_ftp_cmd", "is_ftp_login"),
    "dns_activity": ("service",),
    "same_ip_port": ("is_sm_ips_ports",),
    "packet_loss": ("sloss", "dloss"),
    "missing_ftp_http_fields": ("ct_flw_http_mthd", "is_ftp_login", "ct_ftp_cmd"),
}

# Chuỗi không được xuất hiện trong text card: tên cột nhãn/ID tra đáp án của UNSW và ground truth.
LEAKAGE_RE = re.compile(r"\b(?:attack_cat|record_id|ground[_ ]truth|is_attack)\b|\blabel\s*[:=]", re.I)


class SourceError(ValueError):
    """Nguồn tải về sai sha256, sai host hoặc không đọc được."""


def canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_json(path: Path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate JSON key {key!r} in {Path(path).name}")
            result[key] = value
        return result
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique)


def clean_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------------------------------------------------------------------
# Tải nguồn ghim
# ---------------------------------------------------------------------------------------------------------------

class SameHostRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Chỉ cho chuyển hướng HTTPS cùng host; host khác thì dừng thay vì đi theo im lặng."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old, new = urlparse(req.full_url), urlparse(newurl)
        if new.scheme != "https" or new.hostname != old.hostname:
            raise SourceError(f"Refusing redirect from {old.hostname} to {new.scheme}://{new.hostname}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def default_opener():
    return urllib.request.build_opener(SameHostRedirectHandler())


def validate_lock_entry(entry: dict) -> None:
    for key in ("document_id", "title", "url", "sha256", "filename", "license_note"):
        if not isinstance(entry.get(key), str) or not entry[key].strip():
            raise SourceError(f"Lock entry missing {key}")
    if not re.fullmatch(r"[a-f0-9]{64}", entry["sha256"]):
        raise SourceError(f"{entry['document_id']}: sha256 must be pinned")
    url = urlparse(entry["url"])
    if url.scheme != "https" or not url.hostname or url.username or url.password:
        raise SourceError(f"{entry['document_id']}: URL must be HTTPS without credentials")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}", entry["filename"]) or ".." in entry["filename"]:
        raise SourceError(f"{entry['document_id']}: unsafe cache filename")


def ensure_source(entry: dict, cache_dir: Path, *, opener=None, timeout: float = DOWNLOAD_TIMEOUT_S) -> Path:
    """Trả về đường dẫn file trong cache đã khớp sha256; tải nếu thiếu, từ chối nếu file có sẵn bị lệch."""
    validate_lock_entry(entry)
    cache_dir = Path(cache_dir)
    path = cache_dir / entry["filename"]
    if path.exists():
        actual = sha256_file(path)
        if actual != entry["sha256"]:
            raise SourceError(f"{entry['document_id']}: cached file sha256 {actual} != pinned {entry['sha256']}; "
                              "refusing to use or overwrite it")
        return path
    cache_dir.mkdir(parents=True, exist_ok=True)
    opener = opener or default_opener()
    request = urllib.request.Request(entry["url"], headers={"User-Agent": USER_AGENT})
    part = path.with_name(path.name + ".part")
    digest, size = hashlib.sha256(), 0
    try:
        with opener.open(request, timeout=timeout) as response, open(part, "wb") as handle:
            final_url = getattr(response, "geturl", lambda: entry["url"])()
            if urlparse(final_url).hostname != urlparse(entry["url"]).hostname:
                raise SourceError(f"{entry['document_id']}: response came from another host")
            for block in iter(lambda: response.read(1 << 20), b""):
                size += len(block)
                if size > MAX_DOWNLOAD_BYTES:
                    raise SourceError(f"{entry['document_id']}: download exceeds {MAX_DOWNLOAD_BYTES} bytes")
                digest.update(block)
                handle.write(block)
        if digest.hexdigest() != entry["sha256"]:
            raise SourceError(f"{entry['document_id']}: downloaded sha256 {digest.hexdigest()} != pinned "
                              f"{entry['sha256']}; refusing")
        os.replace(part, path)
    finally:
        if part.exists():
            part.unlink()
    return path


# ---------------------------------------------------------------------------------------------------------------
# NIST SP 800-61r3 -> playbook cards
# ---------------------------------------------------------------------------------------------------------------

NIST_DOC_ID = "nist-ir-2025"
NIST_LABEL = "NIST SP 800-61r3"
NIST_MIN_WORDS, NIST_MAX_WORDS, NIST_TAIL_WORDS, NIST_MERGE_LIMIT = 150, 350, 80, 450
# Các section bỏ qua: front matter (trước Executive Summary, section=None), danh mục tham khảo, viết tắt, change log.
NIST_SKIP_SECTIONS = ("References", "Appendix A.", "Appendix C.")
NIST_PAGE_HEADER_RE = re.compile(r"^(?:NIST SP 800-61r3\b.*|April 2025\b.*|[ivxlc]+|\d+|)$")
NIST_TABLE_HEADER_RE = re.compile(r"^CSF Element CSF Element Description Priority Recommendations, Considerations, Notes$")
NIST_HEADING_RE = re.compile(r"^(?!.*\.\.)(?:Executive Summary|References|Appendix [A-Z]\. [A-Z][^.]*|"
                             r"[1-3]\.(?:\d+\.)?\s+[A-Z][A-Za-z0-9 ,.&()/’'-]{2,90})$")
CSF_ROW_RE = re.compile(r"^((?:GV|ID|PR|DE|RS|RC)\.[A-Z]{2}(?:-\d{2})?)\b")
NIST_UNIT_START_RE = re.compile(r"^(?:•|[RNC]\d+:)")

# Luật gán phase (khai báo trước).
# 1) Mã CSF có trong chunk (luật đầu tiên khớp thắng): GV/ID/PR là chuẩn bị, ID.IM là cải tiến sau sự cố,
#    DE/RS.MA/RS.AN là phát hiện-phân tích, RS.MI (contain + eradicate) là containment và eradication_recovery,
#    RC là khôi phục. RS.CO (truyền thông) không gán phase.
CSF_PHASE_RULES = (
    (re.compile(r"^ID\.IM"), ("post_incident",)),
    (re.compile(r"^(?:GV|ID|PR)\."), ("preparation",)),
    (re.compile(r"^(?:DE\.|RS\.MA|RS\.AN)"), ("detection_analysis",)),
    (re.compile(r"^RS\.MI"), ("containment", "eradication_recovery")),
    (re.compile(r"^RC\."), ("eradication_recovery",)),
)
# 2) Từ khóa: mỗi lần khớp trong heading tính 2 điểm (chỉ khi chunk không có mã CSF), trong text 1 điểm;
#    phase được gán khi tổng >= 2.
PHASE_KEYWORDS = {
    "detection_analysis": re.compile(r"\bdetect\w*|\banaly[sz]\w*|\btriag\w*|\binvestigat\w*|"
                                     r"\bindicators? of compromise\b|\bprecursors?\b", re.I),
    "containment": re.compile(r"\bcontainment\b|\bcontained\b|\bisolat(?:e|ed|es|ing|ion)\b|\bquarantin\w*", re.I),
    "eradication_recovery": re.compile(r"\beradicat\w*|\brecover(?:y|ed|ing|ies)?\b|\brestor(?:e|ed|es|ing|ation)\b|"
                                       r"\brebuild\w*|\bbackups?\b", re.I),
    "post_incident": re.compile(r"\blessons learned\b|\bpost-incident\b|\bafter-action\b|\bimprovements?\b", re.I),
    "preparation": re.compile(r"\bprepar\w*|\bpolic(?:y|ies)\b|\btraining\b|\bexercises?\b|\bplaybooks?\b|"
                              r"\bprocedures?\b", re.I),
}
PHASE_KEYWORD_THRESHOLD = 2


def extract_pdf_pages(path: Path) -> list[tuple[int, str]]:
    """Trang vật lý 1-based (giống llm/corpus_build.py), text thô của pypdf."""
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - phụ thuộc môi trường
        raise SourceError("PDF extraction needs pypdf (llm/requirements-corpus.txt)") from exc
    reader = PdfReader(path)
    if reader.is_encrypted:
        raise SourceError("Encrypted PDF is not supported")
    return [(number, (page.extract_text() or "").replace("\r\n", "\n"))
            for number, page in enumerate(reader.pages, 1)]


def pypdf_version() -> str:
    try:
        from importlib.metadata import version
        return version("pypdf")
    except Exception:  # pragma: no cover
        return "unknown"


def _nist_body_lines(text: str) -> list[str]:
    lines = [line.strip() for line in text.split("\n")]
    start = 0
    while start < min(len(lines), 5) and NIST_PAGE_HEADER_RE.match(lines[start]):
        start += 1
    body = [line for line in lines[start:] if line and not NIST_TABLE_HEADER_RE.match(line)]
    merged, index = [], 0
    while index < len(body):  # chữ cái đầu tách dòng (drop cap), ví dụ "T" + "his publication"
        line = body[index]
        if re.fullmatch(r"[A-Z]", line) and index + 1 < len(body):
            merged.append(line + body[index + 1])
            index += 2
            continue
        merged.append(line)
        index += 1
    return merged


def _join_lines(lines: list[str]) -> str:
    text = ""
    for line in lines:
        if text.endswith("-") and line[:1].islower():
            text += line
        else:
            text = f"{text} {line}" if text else line
    return clean_ws(text)


def _split_long(text: str, limit: int) -> list[str]:
    if len(text.split()) <= limit:
        return [text]
    parts, current = [], []
    for sentence in re.split(r"(?<=[.!?;])\s+", text):
        words = sentence.split()
        while len(words) > limit:  # câu quá dài: cắt theo từ
            if current:
                parts.append(" ".join(current))
                current = []
            parts.append(" ".join(words[:limit]))
            words = words[limit:]
        if current and len(current) + len(words) > limit:
            parts.append(" ".join(current))
            current = []
        current.extend(words)
    if current:
        parts.append(" ".join(current))
    return parts


def nist_phases(section: str, text: str, codes: list[str]) -> list[str]:
    phases = set()
    for code in codes:
        for pattern, tagged in CSF_PHASE_RULES:
            if pattern.match(code):
                phases.update(tagged)
                break
    heading_weight = 0 if codes else 2  # chunk có mã CSF: mã cụ thể hơn heading chung của bảng
    for phase, pattern in PHASE_KEYWORDS.items():
        score = heading_weight * len(pattern.findall(section)) + len(pattern.findall(text))
        if score >= PHASE_KEYWORD_THRESHOLD:
            phases.add(phase)
    return sorted(phases)


def nist_cards(pages: list[tuple[int, str]], source_url: str) -> list[dict]:
    """Chunk theo section/trang thành playbook cards ~150-350 từ, giữ heading làm header ngữ cảnh trong text.

    Đoạn cuối trang ngắn (< NIST_TAIL_WORDS) gộp vào chunk trước cùng section; đoạn đầu trang ngắn gộp vào chunk
    cuối của trang liền trước nếu cùng section (card ghi "PDF pages a-b", ``source.page`` là trang bắt đầu).
    """
    all_chunks, section = [], None
    for page, raw in pages:
        units, current_lines, current_codes = [], [], []

        def flush_unit():
            if current_lines and section and not section.startswith(NIST_SKIP_SECTIONS):
                text = _join_lines(current_lines)
                for piece in _split_long(text, NIST_MAX_WORDS):
                    units.append((section, piece, list(current_codes)))

        for line in _nist_body_lines(raw):
            if NIST_HEADING_RE.match(line):
                flush_unit()
                current_lines, current_codes = [], []
                section = clean_ws(line)
                continue
            code = CSF_ROW_RE.match(line)
            if code or NIST_UNIT_START_RE.match(line):
                flush_unit()
                current_lines, current_codes = [], ([code.group(1)] if code else [])
            current_lines.append(line)
        flush_unit()

        chunks = []
        for unit_section, text, codes in units:
            words = len(text.split())
            last = chunks[-1] if chunks else None
            if (last is None or last["section"] != unit_section
                    or (last["words"] >= NIST_TAIL_WORDS and last["words"] + words > NIST_MAX_WORDS)
                    or last["words"] + words > NIST_MERGE_LIMIT):
                chunks.append({"section": unit_section, "texts": [], "codes": [], "words": 0,
                               "page": page, "end_page": page})
                last = chunks[-1]
            last["texts"].append(text)
            last["codes"].extend(c for c in codes if c not in last["codes"])
            last["words"] += words
        if len(chunks) >= 2 and _can_merge(chunks[-2], chunks[-1]):
            _merge_into(chunks[-2], chunks.pop())
        if chunks and all_chunks and all_chunks[-1]["end_page"] == page - 1 and _can_merge(all_chunks[-1], chunks[0]):
            _merge_into(all_chunks[-1], chunks.pop(0))
        all_chunks.extend(chunks)

    cards, numbers = [], {}
    for chunk in all_chunks:
        page = chunk["page"]
        numbers[page] = numbers.get(page, 0) + 1
        body = " ".join(chunk["texts"])
        codes = chunk["codes"]
        pages_label = f"PDF page {page}" if chunk["end_page"] == page else f"PDF pages {page}-{chunk['end_page']}"
        header = f"{NIST_LABEL} > {chunk['section']} ({pages_label})"
        if codes:
            header += " > CSF " + ", ".join(codes)
        title = f"{NIST_LABEL}: {chunk['section']}, p{page}"
        if codes:
            title += f", {codes[0]}" + (f" to {codes[-1]}" if len(codes) > 1 else "")
        cards.append({
            "card_id": f"playbook:{NIST_DOC_ID}#p{page}-{numbers[page]}",
            "kind": "playbook",
            "title": title,
            "text": f"{header}: {body}",
            "tags": _tags(phases=nist_phases(chunk["section"], body, codes)),
            "source": {"document_id": NIST_DOC_ID, "section": chunk["section"], "page": page, "url": source_url},
        })
    return cards


def _can_merge(prev: dict, tail: dict) -> bool:
    return (tail["words"] < NIST_TAIL_WORDS and tail["section"] == prev["section"]
            and tail["words"] + prev["words"] <= NIST_MERGE_LIMIT)


def _merge_into(prev: dict, tail: dict) -> None:
    prev["texts"].extend(tail["texts"])
    prev["codes"].extend(c for c in tail["codes"] if c not in prev["codes"])
    prev["words"] += tail["words"]
    prev["end_page"] = tail["end_page"]


# ---------------------------------------------------------------------------------------------------------------
# MITRE ATT&CK STIX -> technique / mitigation cards
# ---------------------------------------------------------------------------------------------------------------

ATTACK_DOC_ID = "mitre-attack-enterprise-20-1"
CITATION_RE = re.compile(r"\s*\(Citation:[^()]*(?:\([^()]*\)[^()]*)*\)")
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((?:https?://)[^)\s]*\)")


def clean_attack_text(text: str) -> str:
    """Bỏ "(Citation: ...)", đổi link markdown thành chữ, bỏ thẻ <code>, gom khoảng trắng."""
    text = CITATION_RE.sub("", text or "")
    text = MD_LINK_RE.sub(r"\1", text)
    text = re.sub(r"</?code>", "", text)
    return clean_ws(text)


def _external(obj: dict) -> tuple[str | None, str | None]:
    for ref in obj.get("external_references", []):
        if ref.get("source_name") == "mitre-attack" and ref.get("external_id"):
            return ref["external_id"], ref.get("url")
    return None, None


def _active(obj: dict) -> bool:
    return not obj.get("revoked") and not obj.get("x_mitre_deprecated")


def index_techniques(bundle: dict) -> tuple[dict, set]:
    """ATT&CK id -> object còn hiệu lực; trả kèm tập id chỉ có bản revoked/deprecated."""
    active, inactive = {}, set()
    for obj in bundle.get("objects", []):
        if obj.get("type") != "attack-pattern":
            continue
        tid, _ = _external(obj)
        if not tid:
            continue
        if _active(obj):
            if tid in active:
                raise SourceError(f"Duplicate active ATT&CK technique {tid}")
            active[tid] = obj
        else:
            inactive.add(tid)
    return active, inactive - set(active)


def validate_technique_ids(ids, bundle: dict) -> None:
    active, inactive = index_techniques(bundle)
    bad = sorted(t for t in set(ids) if t not in active)
    if bad:
        details = ", ".join(f"{t} ({'revoked/deprecated' if t in inactive else 'unknown'})" for t in bad)
        raise ValueError(f"ATT&CK ids not usable in the pinned bundle: {details}")


def attack_cards(bundle: dict, technique_ids, technique_categories: dict, technique_observations: dict):
    """Chỉ technique được tham chiếu + mitigation (mitigates) + detection strategy/analytic/data component còn hiệu lực."""
    validate_technique_ids(technique_ids, bundle)
    active, _ = index_techniques(bundle)
    objects = {obj["id"]: obj for obj in bundle.get("objects", []) if "id" in obj}
    wanted = {active[t]["id"]: t for t in technique_ids}
    rels = [o for o in bundle.get("objects", []) if o.get("type") == "relationship" and _active(o)]
    detections, mitigations = {t: [] for t in technique_ids}, {}
    for rel in rels:
        target = wanted.get(rel.get("target_ref"))
        source = objects.get(rel.get("source_ref"))
        if target is None or source is None or not _active(source):
            continue
        if rel.get("relationship_type") == "detects":
            detections[target].append(source)
        elif rel.get("relationship_type") == "mitigates" and source.get("type") == "course-of-action":
            mid, _ = _external(source)
            if mid and mid.startswith("M"):
                mitigations.setdefault(mid, {"obj": source, "uses": {}})["uses"][target] = rel.get("description", "")

    cards, edges = [], []
    for tid in sorted(technique_ids):
        obj = active[tid]
        _, url = _external(obj)
        blocks = [f"{obj['name']} ({tid}), MITRE ATT&CK Enterprise technique."]
        if obj.get("x_mitre_is_subtechnique"):
            parent = tid.split(".")[0]
            parent_name = active[parent]["name"] if parent in active else None
            blocks[0] += f" Sub-technique of {parent}" + (f" {parent_name}." if parent_name else ".")
            if parent in technique_ids:
                edges.append({"src": f"technique:{tid}", "dst": f"technique:{parent}", "rel": "subtechnique_of"})
        tactics = sorted(p["phase_name"] for p in obj.get("kill_chain_phases", [])
                         if p.get("kill_chain_name") == "mitre-attack")
        if tactics:
            blocks[0] += " Tactics: " + ", ".join(tactics) + "."
        if obj.get("x_mitre_platforms"):
            blocks[0] += " Platforms: " + ", ".join(sorted(obj["x_mitre_platforms"])) + "."
        blocks.append(clean_attack_text(obj.get("description", "")))
        if obj.get("x_mitre_detection"):  # bundle cũ (trước v18) còn trường detection dạng text
            blocks.append("Detection: " + clean_attack_text(obj["x_mitre_detection"]))
        blocks.extend(_detection_blocks(detections[tid], objects))
        cards.append({
            "card_id": f"technique:{tid}",
            "kind": "technique",
            "title": f"{tid} {obj['name']}",
            "text": "\n".join(b for b in blocks if b),
            "tags": _tags(techniques=[tid], categories=technique_categories.get(tid, []),
                          observations=technique_observations.get(tid, [])),
            "source": {"document_id": ATTACK_DOC_ID, "section": f"attack-pattern {tid}", "page": None, "url": url},
        })
    for mid in sorted(mitigations):
        entry = mitigations[mid]
        obj, uses = entry["obj"], entry["uses"]
        _, url = _external(obj)
        blocks = [f"{obj['name']} ({mid}), MITRE ATT&CK mitigation. " + clean_attack_text(obj.get("description", ""))]
        for tid in sorted(uses):
            note = clean_attack_text(uses[tid])
            blocks.append(f"For {tid} {active[tid]['name']}: {note}" if note else f"Mitigates {tid} {active[tid]['name']}.")
            edges.append({"src": f"technique:{tid}", "dst": f"mitigation:{mid}", "rel": "mitigated_by"})
        categories = sorted({c for tid in uses for c in technique_categories.get(tid, [])})
        cards.append({
            "card_id": f"mitigation:{mid}",
            "kind": "mitigation",
            "title": f"{mid} {obj['name']}",
            "text": "\n".join(blocks),
            "tags": _tags(techniques=sorted(uses), categories=categories),
            "source": {"document_id": ATTACK_DOC_ID, "section": f"course-of-action {mid}", "page": None, "url": url},
        })
    return cards, edges


# Luật lọc detection (khai báo trước): technique card chỉ giữ analytic có ít nhất một log source MẠNG; analytic chỉ
# dựa trên telemetry host (process, registry, file, syscall, unified log...) bị bỏ. Một log source reference là mạng khi:
# 1) tên log source nằm trong NETWORK_LOG_SOURCES (cảm biến/bản ghi lưu lượng mạng), hoặc tên chứa một từ trong
#    NETWORK_LOG_SOURCE_PATTERNS (Zeek, Suricata, Snort, firewall, IDS/IPS, NetFlow, pcap, VPC flow, NSM); hoặc
# 2) data component của nó thuộc NETWORK_DATA_COMPONENTS và tên log source KHÔNG bắt đầu bằng tiền tố agent host trong
#    HOST_LOG_SOURCE_PREFIXES (ví dụ "WinEventLog:Sysmon" + Network Connection Creation vẫn là telemetry host nên bị bỏ).
# Trong analytic được giữ, chỉ liệt kê log source mạng. Data component (mô hình detection cũ) chỉ giữ khi thuộc
# NETWORK_DATA_COMPONENTS. Technique không còn analytic mạng nào thì ghi NO_NETWORK_ANALYTIC.
NETWORK_LOG_SOURCES = frozenset({
    "ALB:HTTPLogs", "AWS:VPCFlowLogs", "NSM:Connections", "NSM:Flow", "NetFlow:Flow", "Network Traffic",
    "VPCFlowLogs:All",
})
NETWORK_LOG_SOURCE_PATTERNS = re.compile(r"zeek|suricata|snort|firewall|\bids\b|\bips\b|netflow|pcap|vpcflow|^nsm:",
                                         re.I)
NETWORK_DATA_COMPONENTS = frozenset({"Network Connection Creation", "Network Traffic Content", "Network Traffic Flow"})
HOST_LOG_SOURCE_PREFIXES = ("WinEventLog:", "auditd:", "macos:", "linux:", "ebpf:", "fs:", "journald:", "esxi:",
                            "esxcli:", "containerd:", "docker:", "kubernetes:")
NO_NETWORK_ANALYTIC = "No network-log analytic in ATT&CK 20.1 for this technique."


def is_network_log_source(name: str, data_component: str | None) -> bool:
    if not name:
        return False
    if name in NETWORK_LOG_SOURCES or NETWORK_LOG_SOURCE_PATTERNS.search(name):
        return True
    return data_component in NETWORK_DATA_COMPONENTS and not name.startswith(HOST_LOG_SOURCE_PREFIXES)


def _detection_blocks(sources: list[dict], objects: dict) -> list[str]:
    blocks = []
    for source in sorted(sources, key=lambda o: (_external(o)[0] or "", o["id"])):
        ext_id, _ = _external(source)
        if source.get("type") == "x-mitre-detection-strategy":
            lines = []
            analytics = [objects[ref] for ref in source.get("x_mitre_analytic_refs", [])
                         if ref in objects and _active(objects[ref])]
            for analytic in sorted(analytics, key=lambda o: (_external(o)[0] or "", o["id"])):
                network_logs = sorted({
                    ref["name"] for ref in analytic.get("x_mitre_log_source_references", [])
                    if is_network_log_source(ref.get("name", ""),
                                             objects.get(ref.get("x_mitre_data_component_ref"), {}).get("name"))})
                if not network_logs:
                    continue
                an_id, _ = _external(analytic)
                platforms = ", ".join(sorted(analytic.get("x_mitre_platforms", [])))
                line = f"Analytic {an_id}" + (f" [{platforms}]" if platforms else "") + ": "
                line += clean_attack_text(analytic.get("description", ""))
                line += " Network log sources: " + ", ".join(network_logs) + "."
                lines.append(line)
            if lines:
                blocks.append(" ".join([f"Detection strategy {ext_id}: {clean_attack_text(source.get('name', ''))}."]
                                       + lines))
        elif source.get("type") == "x-mitre-data-component":  # mô hình detection cũ: data component detects technique
            if source.get("name") in NETWORK_DATA_COMPONENTS:
                blocks.append(f"Data component {ext_id or ''} {source.get('name', '')}: "
                              + clean_attack_text(source.get("description", "")))
    return blocks or [NO_NETWORK_ANALYTIC]


# ---------------------------------------------------------------------------------------------------------------
# Zeek Conn::Info -> zeek_field cards
# ---------------------------------------------------------------------------------------------------------------

ZEEK_DOC_ID = "zeek-conn-info-9-0-2"
ZEEK_FIELD_PREFIX = "field-Conn::Info$"
# Cột UNSW có thể tương ứng; CHƯA được xác nhận (manifest của D: mapping Zeek -> UNSW chưa thiết lập).
ZEEK_UNSW_UNCONFIRMED = {
    "conn_state": ("state",),
    "duration": ("dur",),
    "id": ("sport", "dsport"),
    "orig_bytes": ("sbytes",),
    "orig_ip_bytes": ("sbytes",),
    "orig_pkts": ("spkts",),
    "proto": ("proto",),
    "resp_bytes": ("dbytes",),
    "resp_ip_bytes": ("dbytes",),
    "resp_pkts": ("dpkts",),
    "service": ("service",),
}


class ZeekFieldParser(HTMLParser):
    """Đọc các field của record Conn::Info trong trang Sphinx của Zeek (dt id="field-Conn::Info$x" + dd)."""

    BLOCK = {"p", "div", "li", "br", "tr", "table", "pre", "dt", "dd"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.fields, self.name, self.in_dt, self.dd_depth = [], None, False, 0
        self.dt_parts, self.dd_parts = [], []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "dt" and (attrs.get("id") or "").startswith(ZEEK_FIELD_PREFIX) and self.dd_depth == 0:
            self.name, self.in_dt, self.dt_parts = attrs["id"][len(ZEEK_FIELD_PREFIX):], True, []
            return
        if tag == "dd" and self.name and not self.in_dt:
            self.dd_depth += 1
            if self.dd_depth == 1:
                self.dd_parts = []
                return
        if self.dd_depth:
            if tag in self.BLOCK:
                self.dd_parts.append("\n")
            elif tag in {"td", "th"}:
                self.dd_parts.append(" | ")

    def handle_endtag(self, tag):
        if tag == "dt" and self.in_dt:
            self.in_dt = False
        elif tag == "dd" and self.dd_depth:
            self.dd_depth -= 1
            if self.dd_depth == 0:
                self.fields.append((self.name, "".join(self.dt_parts), "".join(self.dd_parts)))
                self.name = None
        elif self.dd_depth and tag in self.BLOCK:
            self.dd_parts.append("\n")

    def handle_data(self, data):
        if self.in_dt:
            self.dt_parts.append(data)
        elif self.dd_depth:
            self.dd_parts.append(data)


def _zeek_description(raw: str) -> str:
    lines = [clean_ws(line) for line in raw.split("\n")]
    text = " ".join(line for line in lines if line)
    text = text.replace(":zeek:see:", "")
    text = re.sub(r"\s+\|", " |", text)
    text = re.sub(r"\|\s+\|", "|", text)
    return clean_ws(text)


def zeek_cards(html: str, source_url: str) -> list[dict]:
    parser = ZeekFieldParser()
    parser.feed(html)
    parser.close()
    cards, seen = [], set()
    for name, dt, dd in parser.fields:
        if name in seen:
            raise SourceError(f"Duplicate Zeek field {name}")
        seen.add(name)
        signature = clean_ws(dt)
        if "&log" not in signature:  # chỉ field thực sự ghi ra conn.log
            continue
        match = re.match(r"^[\w.]+\s*:\s*(.+?)\s*(?:&|$)", signature)
        ztype = re.sub(r"\s*([\[\],])\s*", r"\1", match.group(1)) if match else "unknown"
        attrs = [a for a in ("&log", "&optional", "&default") if a in signature]
        text = (f"Zeek conn.log field {name} (type {ztype}; attributes {' '.join(attrs)}), record Conn::Info, "
                f"Zeek 9.0.2: {_zeek_description(dd)}")
        related = ZEEK_UNSW_UNCONFIRMED.get(name)
        if related:
            text += (f" related_unsw_feature_unconfirmed: {', '.join(related)} (possible UNSW-NB15 counterpart only; "
                     "the Zeek to UNSW-NB15 mapping is not established and the semantics may differ).")
        cards.append({
            "card_id": f"zeek:conn#{name}",
            "kind": "zeek_field",
            "title": f"Zeek conn.log: {name}",
            "text": text,
            "tags": _tags(),
            "source": {"document_id": ZEEK_DOC_ID, "section": f"Conn::Info${name}", "page": None,
                       "url": f"{source_url}#field-Conn::Info${name}"},
        })
    if not cards:
        raise SourceError("No Conn::Info fields found in Zeek page")
    return cards


# ---------------------------------------------------------------------------------------------------------------
# UNSW feature cards (inventory + bins train)
# ---------------------------------------------------------------------------------------------------------------

INVENTORY_DOC_ID = "unsw-nb15-feature-inventory"
QUANTILES_DOC_ID = "rag-lab-train-quantiles"
# Gợi ý điều tra chỉ cho cột ý nghĩa rõ, không nói tới tấn công cụ thể.
FEATURE_HINTS = {
    "dur": "very short flows are common for probes and failed connections; very long flows may be persistent sessions or bulk transfers.",
    "sbytes": "unusually high values mean the source sent much more data than typical; values near zero mean the source sent little or no payload.",
    "dbytes": "zero means the destination sent nothing back; unusually high values mean large responses or downloads.",
    "spkts": "very few source packets fits short probes or single requests; many packets fits sustained sending.",
    "dpkts": "zero means no reply packets were seen from the destination; high values mean a long or busy response stream.",
    "sload": "a send rate far above the train distribution means the source pushed traffic unusually fast.",
    "dload": "a reply rate far above the train distribution means the destination answered with unusually fast traffic.",
    "sttl": "values outside the common train values may reflect a different path length, operating system or crafted packets.",
    "dttl": "values outside the common train values may reflect a different path length, operating system or crafted packets.",
    "sloss": "high values mean many source packets were retransmitted or dropped, for example under congestion.",
    "dloss": "high values mean many destination packets were retransmitted or dropped, for example under congestion.",
    "ct_srv_src": "a high count means the same source repeatedly used the same service in recent connections.",
    "ct_srv_dst": "a high count means the same destination repeatedly received the same service in recent connections.",
    "ct_dst_ltm": "a high count means many recent connections went to the same destination address.",
    "ct_src_ltm": "a high count means many recent connections came from the same source address.",
    "ct_src_dport_ltm": "a high count means the same source repeatedly targeted the same destination port in recent connections.",
    "ct_dst_sport_ltm": "a high count means the same destination repeatedly saw the same source port in recent connections.",
    "ct_dst_src_ltm": "a high count means many recent connections between the same source and destination pair.",
}
INVENTORY_FIXES = ((r"\?ow\b", "flow"),)  # lỗi mã hóa ký tự "fl" trong file mô tả gốc


def _fmt(value) -> str:
    value = float(value)
    if value.is_integer():
        return str(int(value))
    if abs(value) >= 1000:
        return f"{value:.1f}"
    return f"{value:.6g}"


def read_inventory(path: Path) -> dict:
    rows = {}
    with open(path, encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            column = (row.get("column") or "").strip()
            if column:
                description = clean_ws(row.get("Description") or "")
                for pattern, replacement in INVENTORY_FIXES:
                    description = re.sub(pattern, replacement, description)
                rows[column] = {"type": clean_ws(row.get("Type") or "").lower(), "description": description}
    return rows


# Thẻ feature v2 (tùy chọn, cờ --feature-cards v2; protocol v5 mục feature_cards_v2, chưa bật trong v5): câu phân
# biệt chiều cho sload/dload.
FEATURE_DIRECTION_V2 = {
    "sload": "Direction: sload counts the source-to-destination direction (bits per second sent by the source host); "
             "dload is the reverse direction. Because the rate is divided by the flow duration, flows with dur near 0 "
             "can show very large sload values.",
    "dload": "Direction: dload counts the destination-to-source direction (bits per second sent back by the "
             "destination host); sload is the forward direction. dload is 0 when the destination sent no bytes "
             "(dbytes = 0).",
}


def feature_cards(inventory: dict, quantiles: dict, source_url: str, version: str = "v1") -> list[dict]:
    if version not in FEATURE_CARD_VERSIONS:
        raise ValueError(f"Unknown feature card version {version!r}")
    bins, missing = quantiles["bins"], quantiles.get("train_missing_rate", {})
    train_rows = quantiles.get("train_rows")
    feature_obs = {}
    for observation, features in OBSERVATION_FEATURES.items():
        for feature in features:
            feature_obs.setdefault(feature, set()).add(observation)
    cards = []
    for column in sorted(bins):
        if column not in inventory:
            raise ValueError(f"Feature {column} missing from feature inventory")
        spec, info = bins[column], inventory[column]
        rows_text = f"{train_rows:,} train rows" if isinstance(train_rows, int) else "train rows"
        parts = [f"UNSW-NB15 feature {column} ({info['type']}): {info['description'].rstrip('. ')}."]
        if spec["kind"] == "num":
            edges = spec["edges"]
            if not edges:
                parts.append(f"Train distribution ({rows_text}): no non-missing values.")
            elif len(edges) == 1 and version == "v2":
                parts.append(f"Train distribution ({rows_text}): p10 and p90 are both {_fmt(edges[0])}, so at least "
                             f"80% of train rows with a value equal {_fmt(edges[0])}; any other value is uncommon "
                             "in train.")
            elif len(edges) == 1:
                parts.append(f"Train distribution ({rows_text}): all nine deciles p10 to p90 equal {_fmt(edges[0])}.")
            elif len(edges) == 9:
                parts.append(f"Train distribution ({rows_text}): p10 = {_fmt(edges[0])}, p50 = {_fmt(edges[4])}, "
                             f"p90 = {_fmt(edges[8])}.")
            else:
                listed = ", ".join(_fmt(e) for e in edges)
                parts.append(f"Train distribution ({rows_text}): the nine deciles p10 to p90 collapse to "
                             f"{len(edges)} distinct values ({listed}) because of ties; p10 = {_fmt(edges[0])}, "
                             f"p90 = {_fmt(edges[-1])}, the median is one of the tied values.")
        else:
            top = spec["top"]
            parts.append(f"Most frequent train values, ranked ({len(top)} shown): {', '.join(map(str, top))}.")
        rate = missing.get(column)
        if rate is not None:
            parts.append(f"Missing rate in train: {rate * 100:.2f}%.")
        observations = sorted(feature_obs.get(column, ()))
        if observations:
            parts.append("Profiler observations that use this feature: " + ", ".join(observations) + ".")
        if version == "v2" and column in FEATURE_DIRECTION_V2:
            parts.append(FEATURE_DIRECTION_V2[column])
        if column in FEATURE_HINTS:
            parts.append("Investigation hint (context only, not evidence of an attack): " + FEATURE_HINTS[column])
        cards.append({
            "card_id": f"feature:{column}",
            "kind": "feature",
            "title": f"UNSW-NB15 feature {column}",
            "text": " ".join(parts),
            "tags": _tags(features=[column], observations=observations),
            "source": {"document_id": INVENTORY_DOC_ID, "section": f"feature {column}", "page": None,
                       "url": source_url},
        })
    return cards


# ---------------------------------------------------------------------------------------------------------------
# Category cards (diễn giải riêng theo Moustafa & Slay, MilCIS 2015)
# ---------------------------------------------------------------------------------------------------------------

PAPER_DOC_ID = "unsw-nb15-paper"
PAPER_CITATION = ("Moustafa N, Slay J. UNSW-NB15: a comprehensive data set for network intrusion detection systems "
                  "(UNSW-NB15 network data set). Military Communications and Information Systems Conference "
                  "(MilCIS) 2015. doi:10.1109/MilCIS.2015.7348942")
PAPER_URL = "https://doi.org/10.1109/MilCIS.2015.7348942"
CATEGORY_TEXT = {
    "Analysis": "groups several intrusion types, including port scanning, spam and penetration attempts "
                "through HTML files.",
    "Backdoor": "covers ways of getting around normal authentication so that a host or its data can be reached "
                "covertly later.",
    "DoS": "covers attempts to make a host or network service unavailable to legitimate users, for example by "
           "overloading or disrupting it.",
    "Exploits": "covers attacks in which the attacker uses a known flaw in an operating system or application to "
                "take advantage of the vulnerable software.",
    "Fuzzers": "covers attempts to make a program or network stop working or crash by sending it large amounts of "
               "randomly generated input.",
    "Generic": "covers a technique that works against block ciphers in general, given the block and key size, "
               "without depending on how the cipher is built.",
    "Reconnaissance": "covers information gathering about the target network and hosts, such as probing to find "
                      "systems and services.",
    "Shellcode": "covers attacks carrying a small piece of code used as the payload when a software vulnerability "
                 "is exploited.",
    "Worms": "covers malicious code that copies itself to spread to other hosts, usually over the network, by "
             "relying on security weaknesses of the target.",
}


def validate_category_map(decl: dict) -> None:
    categories = decl.get("categories")
    if not isinstance(categories, dict) or set(categories) != set(UNSW_CATEGORIES):
        raise ValueError("category_map must declare exactly the 9 UNSW-NB15 attack categories")
    for name, entries in categories.items():
        seen = set()
        for entry in entries:
            tid = entry.get("technique")
            if not isinstance(tid, str) or not re.fullmatch(r"T\d{4}(?:\.\d{3})?", tid):
                raise ValueError(f"{name}: invalid technique id {tid!r}")
            if tid in seen:
                raise ValueError(f"{name}: duplicate technique {tid}")
            seen.add(tid)
            if entry.get("confidence") not in CONFIDENCE or not str(entry.get("rationale", "")).strip():
                raise ValueError(f"{name}/{tid}: confidence and rationale are required")
        if not entries and not str(decl.get("unmapped", {}).get(name, "")).strip():
            raise ValueError(f"{name}: empty mapping needs a reason in 'unmapped'")


def validate_observation_map(decl: dict) -> None:
    mapped = set()
    for edge in decl.get("edges", []):
        observation, tid = edge.get("observation"), edge.get("technique")
        if observation not in OBSERVATION_FEATURES:
            raise ValueError(f"Unknown observation {observation!r} (must be a profiler label from llm/lab/README.md)")
        if not isinstance(tid, str) or not re.fullmatch(r"T\d{4}(?:\.\d{3})?", tid):
            raise ValueError(f"{observation}: invalid technique id {tid!r}")
        if edge.get("confidence") not in CONFIDENCE or not str(edge.get("rationale", "")).strip():
            raise ValueError(f"{observation}/{tid}: confidence and rationale are required")
        mapped.add(observation)
    for observation in decl.get("unmapped", {}):
        if observation not in OBSERVATION_FEATURES:
            raise ValueError(f"Unknown observation {observation!r} in 'unmapped'")
        if observation in mapped:
            raise ValueError(f"Observation {observation} is both mapped and unmapped")


def category_cards(decl: dict, technique_names: dict) -> list[dict]:
    cards = []
    for name in sorted(decl["categories"]):
        entries = decl["categories"][name]
        text = (f"UNSW-NB15 attack category {name}: in the dataset description this category "
                f"{CATEGORY_TEXT[name]} UNSW-NB15 attack traffic was generated in a lab with the IXIA PerfectStorm "
                "tool, so the category names a dataset class, not a confirmed intrusion.")
        if entries:
            mapped = "; ".join(f"{e['technique']} {technique_names.get(e['technique'], '')} ({e['confidence']}): "
                               f"{e['rationale'].rstrip('. ')}" for e in entries)
            text += f" Declared ATT&CK mapping for lab evaluation: {mapped}."
        else:
            text += f" No ATT&CK mapping is declared: {decl.get('unmapped', {}).get(name, '')}"
        text += f" Source (paraphrased, not quoted): {PAPER_CITATION}."
        cards.append({
            "card_id": f"category:{name}",
            "kind": "category",
            "title": f"UNSW-NB15 category {name}",
            "text": clean_ws(text),
            "tags": _tags(categories=[name], techniques=[e["technique"] for e in entries]),
            "source": {"document_id": PAPER_DOC_ID, "section": "attack categories", "page": None, "url": PAPER_URL},
        })
    return cards


# ---------------------------------------------------------------------------------------------------------------
# Lắp KB
# ---------------------------------------------------------------------------------------------------------------

def _tags(*, features=(), observations=(), techniques=(), categories=(), phases=()) -> dict:
    return {"features": sorted(set(features)), "observations": sorted(set(observations)),
            "techniques": sorted(set(techniques)), "categories": sorted(set(categories)),
            "phases": sorted(set(phases))}


def kb_digest(kb: dict) -> str:
    return sha256_bytes(canonical({k: v for k, v in kb.items() if k != "kb_sha256"}).encode("utf-8"))


def edges_v2_block(bundle: dict, base_cards: list[dict], decl: dict, source_sha256: str | None) -> dict:
    """Khóa ``edges_v2`` của KB (protocol v5): cạnh suggests v2, card technique cho đích chưa có trong KB (dựng từ
    bundle ghim, chỉ vào context qua graph expansion), cạnh mitigated_by của chúng tới card mitigation đã có, và tag
    observation của mọi card technique theo bảng v2. Không đổi card hay graph mặc định."""
    validate_observation_map(decl)
    base_ids = {card["card_id"] for card in base_cards}
    v2_ids = sorted({edge["technique"] for edge in decl.get("edges", [])})
    validate_technique_ids(v2_ids, bundle)
    observations: dict[str, set] = {}
    for edge in decl.get("edges", []):
        observations.setdefault(edge["technique"], set()).add(edge["observation"])
    extra = [tid for tid in v2_ids if f"technique:{tid}" not in base_ids]
    cards, attack_edges = attack_cards(bundle, extra, {}, observations) if extra else ([], [])
    technique_cards = [card for card in cards if card["kind"] == "technique"]
    for card in technique_cards:
        if LEAKAGE_RE.search(card["text"]) or LEAKAGE_RE.search(card["title"]):
            raise ValueError(f"{card['card_id']}: card text contains a label-like field name")
    graph_edges = [e for e in attack_edges if e["rel"] == "mitigated_by" and e["dst"] in base_ids]
    for tid in extra:
        parent = tid.split(".")[0]
        if "." in tid and f"technique:{parent}" in base_ids:
            graph_edges.append({"src": f"technique:{tid}", "dst": f"technique:{parent}", "rel": "subtechnique_of"})
    suggests = [{"src": f"observation:{e['observation']}", "dst": f"technique:{e['technique']}", "rel": "suggests",
                 "confidence": e["confidence"]} for e in decl.get("edges", [])]
    technique_ids = sorted({c["card_id"].split(":", 1)[1] for c in base_cards if c["kind"] == "technique"} | set(extra))
    unique = {canonical(e): e for e in graph_edges}
    return {
        "table": f"repo:{OBSERVATION_MAP_V2_REL}",
        "sha256": source_sha256,
        "attack_version": decl.get("attack_version"),
        "suggests": sorted(suggests, key=lambda e: (e["src"], e["dst"])),
        "technique_cards": sorted(technique_cards, key=lambda c: c["card_id"]),
        "graph_edges": sorted(unique.values(), key=lambda e: (e["src"], e["rel"], e["dst"])),
        "technique_observations": {f"technique:{t}": sorted(observations.get(t, ())) for t in technique_ids},
        "unmapped": sorted(decl.get("unmapped", {})),
    }


def assemble_kb(*, sources: list[dict], nist_pages, bundle: dict, zeek_html: str, inventory: dict,
                quantiles: dict, category_decl: dict, observation_decl: dict, urls: dict,
                observation_decl_v2: dict | None = None, observation_v2_sha256: str | None = None,
                feature_cards_version: str = "v1") -> dict:
    validate_category_map(category_decl)
    validate_observation_map(observation_decl)
    category_ids = [e["technique"] for entries in category_decl["categories"].values() for e in entries]
    observation_ids = [e["technique"] for e in observation_decl.get("edges", [])]
    technique_ids = sorted(set(category_ids) | set(observation_ids))
    validate_technique_ids(technique_ids, bundle)

    technique_categories, technique_observations = {}, {}
    for name, entries in category_decl["categories"].items():
        for entry in entries:
            technique_categories.setdefault(entry["technique"], set()).add(name)
    for edge in observation_decl.get("edges", []):
        technique_observations.setdefault(edge["technique"], set()).add(edge["observation"])

    active, _ = index_techniques(bundle)
    cards = []
    cards += nist_cards(nist_pages, urls[NIST_DOC_ID])
    attack, edges = attack_cards(bundle, technique_ids, technique_categories, technique_observations)
    cards += attack
    cards += zeek_cards(zeek_html, urls[ZEEK_DOC_ID])
    cards += feature_cards(inventory, quantiles, urls[INVENTORY_DOC_ID], version=feature_cards_version)
    cards += category_cards(category_decl, {t: active[t]["name"] for t in technique_ids})

    for observation, features in OBSERVATION_FEATURES.items():
        for feature in features:
            edges.append({"src": f"feature:{feature}", "dst": f"observation:{observation}", "rel": "evidence_for"})
    for edge in observation_decl.get("edges", []):
        edges.append({"src": f"observation:{edge['observation']}", "dst": f"technique:{edge['technique']}",
                      "rel": "suggests", "confidence": edge["confidence"]})

    ids = [card["card_id"] for card in cards]
    if len(ids) != len(set(ids)):
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        raise ValueError(f"Duplicate card ids: {dupes[:5]}")
    for card in cards:
        if set(card["tags"]["phases"]) - set(PHASES):
            raise ValueError(f"{card['card_id']}: unknown phase")
        if set(card["tags"]["observations"]) - set(OBSERVATION_FEATURES):
            raise ValueError(f"{card['card_id']}: unknown observation")
        if LEAKAGE_RE.search(card["text"]) or LEAKAGE_RE.search(card["title"]):
            raise ValueError(f"{card['card_id']}: card text contains a label-like field name")

    unique_edges = {canonical(e): e for e in edges}
    kb = {
        "kb_version": KB_VERSION,
        "sources": sorted(sources, key=lambda s: s["document_id"]),
        "cards": sorted(cards, key=lambda c: c["card_id"]),
        "graph": {"edges": sorted(unique_edges.values(), key=lambda e: (e["src"], e["rel"], e["dst"]))},
        "category_map": {name: [e["technique"] for e in category_decl["categories"][name]]
                         for name in sorted(category_decl["categories"])},
    }
    if feature_cards_version != "v1":
        kb["feature_cards_version"] = feature_cards_version
    if observation_decl_v2 is not None:
        kb["edges_v2"] = edges_v2_block(bundle, kb["cards"], observation_decl_v2, observation_v2_sha256)
    kb["kb_sha256"] = kb_digest(kb)
    return kb


def kb_source(document_id, title, url, sha256, license_note, **extra) -> dict:
    entry = {"document_id": document_id, "title": title, "url": url, "sha256": sha256, "license_note": license_note}
    entry.update(extra)
    return entry


def build(cache_dir: Path, output: Path, *, repo_root: Path = REPO_ROOT, lock_path: Path = LOCK_PATH,
          opener=None, edges_v2: bool = False, feature_cards_version: str = "v1") -> dict:
    lock = read_json(lock_path)
    entries = {entry["document_id"]: entry for entry in lock["sources"]}
    for required in (NIST_DOC_ID, ATTACK_DOC_ID, ZEEK_DOC_ID):
        if required not in entries:
            raise SourceError(f"sources.lock.json lacks {required}")
    paths = {doc_id: ensure_source(entry, Path(cache_dir), opener=opener) for doc_id, entry in entries.items()}

    inventory_path = Path(repo_root) / INVENTORY_REL
    quantiles_path = Path(repo_root) / "llm/lab/kb/train-quantiles.json"
    category_path = Path(repo_root) / "llm/lab/kb/category_map.json"
    observation_path = Path(repo_root) / "llm/lab/kb/observation_techniques.json"
    observation_v2_path = Path(repo_root) / OBSERVATION_MAP_V2_REL

    sources = []
    for doc_id, entry in entries.items():
        extra = {"publisher": entry.get("publisher"), "revision": entry.get("revision")}
        if doc_id == NIST_DOC_ID:
            extra["extractor"] = f"pypdf {pypdf_version()}"
        sources.append(kb_source(doc_id, entry["title"], entry["url"], entry["sha256"], entry["license_note"], **extra))
    sources += [
        kb_source(INVENTORY_DOC_ID, "UNSW-NB15 feature descriptions (repo audit copy of the dataset feature list)",
                  f"repo:{INVENTORY_REL}", sha256_file(inventory_path),
                  "Descriptions come from the UNSW-NB15 feature list (NUSW-NB15_features.csv) as recorded in the "
                  "repo data audit. UNSW-NB15 is published by UNSW Canberra for research use; cite Moustafa and "
                  "Slay (2015) when reusing. Card texts add train-only statistics and project wording."),
        kb_source(QUANTILES_DOC_ID, "Train-only quantile bins for the 43 model features (A, PR #121)",
                  "repo:llm/lab/kb/train-quantiles.json", sha256_file(quantiles_path),
                  "Project-derived statistics from the UNSW-NB15 train split only; no labels or record ids."),
        kb_source("rag-lab-category-map", "Declared UNSW-NB15 category to ATT&CK mapping (project)",
                  "repo:llm/lab/kb/category_map.json", sha256_file(category_path),
                  "Project declaration; technique ids verified against the pinned ATT&CK 20.1 bundle."),
        kb_source("rag-lab-observation-techniques", "Declared observation to ATT&CK edges (project)",
                  "repo:llm/lab/kb/observation_techniques.json", sha256_file(observation_path),
                  "Project declaration; suggestions for lookup, not attack conclusions."),
        kb_source(PAPER_DOC_ID, "UNSW-NB15: a comprehensive data set for network intrusion detection systems",
                  PAPER_URL, None,
                  "Citation only (no bytes used): category card texts are the project's own paraphrase of the "
                  f"dataset paper, no text copied. {PAPER_CITATION}."),
    ]
    with open(paths[ATTACK_DOC_ID], "rb") as handle:
        bundle = json.load(handle)
    kb = assemble_kb(
        sources=sources,
        nist_pages=extract_pdf_pages(paths[NIST_DOC_ID]),
        bundle=bundle,
        zeek_html=paths[ZEEK_DOC_ID].read_text(encoding="utf-8"),
        inventory=read_inventory(inventory_path),
        quantiles=read_json(quantiles_path),
        category_decl=read_json(category_path),
        observation_decl=read_json(observation_path),
        observation_decl_v2=read_json(observation_v2_path) if edges_v2 else None,
        observation_v2_sha256=sha256_file(observation_v2_path) if edges_v2 else None,
        feature_cards_version=feature_cards_version,
        urls={NIST_DOC_ID: entries[NIST_DOC_ID]["url"], ZEEK_DOC_ID: entries[ZEEK_DOC_ID]["url"],
              INVENTORY_DOC_ID: f"repo:{INVENTORY_REL}"},
    )
    write_kb(kb, Path(output))
    return kb


def dumps_kb(kb: dict) -> str:
    return json.dumps(kb, ensure_ascii=False, sort_keys=True, indent=1, allow_nan=False) + "\n"


def write_kb(kb: dict, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_name(output.name + ".tmp")
    tmp.write_text(dumps_kb(kb), encoding="utf-8")
    os.replace(tmp, output)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build the RAG lab KB from pinned sources")
    parser.add_argument("--cache-dir", required=True, type=Path, help="thư mục giữ nguồn tải về (không commit)")
    parser.add_argument("--output", required=True, type=Path, help="đường dẫn kb.json")
    parser.add_argument("--repo-root", type=Path, default=REPO_ROOT)
    parser.add_argument("--edges-v2", action="store_true",
                        help="thêm khóa edges_v2 (bảng cạnh v2, protocol v5); card/graph mặc định không đổi")
    parser.add_argument("--feature-cards", choices=FEATURE_CARD_VERSIONS, default="v1",
                        help="text thẻ feature (v2 chưa bật trong protocol v5; mặc định v1)")
    args = parser.parse_args(argv)
    kb = build(args.cache_dir, args.output, repo_root=args.repo_root, edges_v2=args.edges_v2,
               feature_cards_version=args.feature_cards)
    counts = {}
    for card in kb["cards"]:
        counts[card["kind"]] = counts.get(card["kind"], 0) + 1
    print(json.dumps({"kb_sha256": kb["kb_sha256"], "cards": counts, "edges": len(kb["graph"]["edges"])},
                     sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
