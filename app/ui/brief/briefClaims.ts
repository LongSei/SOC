/**
 * Claim <-> nguồn cho UI brief. Chỉ trình bày, không chấm và không sửa nội dung brief.
 *
 * BriefResult v1 không có danh sách claim: citation nằm inline dạng `[source_id]` trong
 * summary, checklist và uncertainty. "Claim" ở đây là câu (hoặc bước checklist) có ít nhất
 * một citation inline, tách theo cùng luật câu với `llm/brief_units.py`. Đây là ứng viên để
 * người đọc tự kiểm, không khẳng định mỗi câu là đúng một claim thực tế.
 *
 * Module không import gì để test node chạy được sau khi transpile một file.
 */

export type ClaimSection = "summary" | "checklist" | "uncertainty" | "structured";

export interface ClaimCitation {
  sourceId: string;
  /** Quote nguyên văn do producer gửi (chỉ có khi có trường `claims` đề xuất). */
  quote: string | null;
}

export interface BriefClaim {
  id: string;
  section: ClaimSection;
  text: string;
  citations: ClaimCitation[];
  /** `inline`: suy ra từ `[id]` trong text v1; `structured`: từ trường `claims` đề xuất. */
  origin: "inline" | "structured";
}

export interface TextSegment {
  text: string;
  claim: BriefClaim | null;
}

const CITATION = /\[([^\[\]\n]+)\]/gu;

export function inlineCitations(text: string): string[] {
  const ids: string[] = [];
  for (const match of text.matchAll(CITATION)) {
    const id = match[1].trim();
    if (id && !ids.includes(id)) ids.push(id);
  }
  return ids;
}

/** Ranh giới câu: sau . ! ? (có thể kèm citation ngay sau dấu câu) rồi chữ hoa, hoặc xuống dòng. */
const BOUNDARY = /(?<=[.!?]|[.!?]\s?\[[^\[\]\n]+\])\s+(?=\p{Lu})|\n+/gu;

function sentenceSpans(value: string): [number, number][] {
  const spans: [number, number][] = [];
  const push = (left: number, right: number) => {
    while (left < right && /\s/u.test(value[left])) left++;
    while (right > left && /\s/u.test(value[right - 1])) right--;
    if (left < right) spans.push([left, right]);
  };
  let start = 0;
  for (const match of value.matchAll(BOUNDARY)) {
    push(start, match.index!);
    start = match.index! + match[0].length;
  }
  push(start, value.length);
  return spans;
}

/**
 * Tách text thành đoạn liên tiếp; nối `text` của mọi đoạn trả lại đúng chuỗi gốc.
 * Đoạn có citation mang `claim`; khoảng trắng và câu không cite giữ nguyên dạng text thường.
 */
export function segmentClaims(value: string, section: ClaimSection, idPrefix: string): TextSegment[] {
  const segments: TextSegment[] = [];
  let cursor = 0;
  let index = 0;
  for (const [left, right] of sentenceSpans(value)) {
    if (left > cursor) segments.push({ text: value.slice(cursor, left), claim: null });
    const text = value.slice(left, right);
    const ids = inlineCitations(text);
    const claim = ids.length > 0
      ? { id: `${idPrefix}-${index++}`, section, text, origin: "inline" as const,
          citations: ids.map(sourceId => ({ sourceId, quote: null })) }
      : null;
    segments.push({ text, claim });
    cursor = right;
  }
  if (cursor < value.length) segments.push({ text: value.slice(cursor), claim: null });
  return segments;
}

/** Bước checklist là một đơn vị: cả bước là claim nếu có citation. */
export function checklistClaim(item: string, idPrefix: string): BriefClaim | null {
  const ids = inlineCitations(item);
  return ids.length === 0 ? null : {
    id: idPrefix, section: "checklist", text: item, origin: "inline",
    citations: ids.map(sourceId => ({ sourceId, quote: null })),
  };
}

/**
 * Đọc trường `claims` ĐỀ XUẤT (chưa có trong BriefResult v1). Dạng nhận:
 * `[{text, section?, citations: [{source_id | card_id, quote?}]}]`. Phần tử sai dạng bị bỏ và đếm.
 */
export function structuredClaims(raw: unknown): { claims: BriefClaim[]; rejected: number } | null {
  if (!Array.isArray(raw)) return null;
  const claims: BriefClaim[] = [];
  let rejected = 0;
  raw.forEach((item, index) => {
    const record = item && typeof item === "object" ? item as Record<string, unknown> : null;
    const text = typeof record?.text === "string" ? record.text.trim() : "";
    const rawCitations = Array.isArray(record?.citations) ? record!.citations as unknown[] : [];
    const citations: ClaimCitation[] = [];
    for (const entry of rawCitations) {
      const cit = entry && typeof entry === "object" ? entry as Record<string, unknown> : null;
      const id = typeof cit?.source_id === "string" ? cit.source_id : typeof cit?.card_id === "string" ? cit.card_id : "";
      if (!id.trim()) continue;
      citations.push({ sourceId: id.trim(), quote: typeof cit?.quote === "string" && cit.quote.trim() ? cit.quote : null });
    }
    if (!text || citations.length === 0 || citations.length !== rawCitations.length) { rejected++; return; }
    claims.push({ id: `structured-${index}`, section: "structured", text, citations, origin: "structured" });
  });
  return { claims, rejected };
}

// ------------------------------------------------------------------------------------------
// Loại thẻ và mã thẻ
// ------------------------------------------------------------------------------------------

export type SourceKind =
  | "feature" | "technique" | "mitigation" | "playbook" | "zeek_field" | "observation" | "category"
  | "corpus_passage" | "development_doc" | "unknown";

export interface SourceDescriptor {
  kind: SourceKind;
  kindLabel: string;
  /** Phần mã sau tiền tố loại (vd `T1046`, `sbytes`), hoặc id đầy đủ nếu không có tiền tố. */
  code: string;
  note: string | null;
}

const KIND_PREFIX: Record<string, [SourceKind, string, string | null]> = {
  feature: ["feature", "Thẻ feature", null],
  technique: ["technique", "Thẻ kỹ thuật (technique)", "Kỹ thuật là giả thuyết tham chiếu, không phải kết luận."],
  mitigation: ["mitigation", "Thẻ biện pháp giảm thiểu (mitigation)", "Gợi ý để người phân tích tự quyết; không có gì được tự động thực thi."],
  playbook: ["playbook", "Thẻ playbook", null],
  zeek: ["zeek_field", "Thẻ trường Zeek", null],
  observation: ["observation", "Thẻ quan sát", null],
  category: ["category", "Thẻ nhóm tấn công (category)", "Nhóm tấn công chỉ là nhãn tham chiếu của thẻ, không phải kết luận về luồng. Nhóm tấn công rất mơ hồ: nhiều flow có feature trùng hệt flow thuộc nhóm khác."],
};

/** Loại thẻ suy từ chính source_id; không đoán khi id không có tiền tố đã biết. */
export function describeSource(sourceId: string): SourceDescriptor {
  const prefix = /^([a-z_]+):(.+)$/u.exec(sourceId);
  if (prefix && KIND_PREFIX[prefix[1]]) {
    const [kind, kindLabel, note] = KIND_PREFIX[prefix[1]];
    return { kind, kindLabel, code: prefix[2], note };
  }
  if (sourceId.split("#")[0].endsWith(".md")) {
    return { kind: "development_doc", kindLabel: "Tài liệu development (.md)", code: sourceId, note: null };
  }
  if (/^[A-Za-z0-9][\w.-]*#[\w.-]+$/u.test(sourceId)) {
    return { kind: "corpus_passage", kindLabel: "Đoạn tài liệu corpus", code: sourceId,
      note: "Runtime v1 chưa gắn loại thẻ (feature/technique/playbook/mitigation) cho đoạn này." };
  }
  return { kind: "unknown", kindLabel: "Nguồn chưa rõ loại", code: sourceId, note: null };
}

// ------------------------------------------------------------------------------------------
// Định vị câu được cite trong text nguồn
// ------------------------------------------------------------------------------------------

export type CitedSpan =
  | { kind: "quote"; start: number; end: number }
  | { kind: "quote_missing" }
  | { kind: "overlap"; start: number; end: number; shared: string[]; claimTokens: number }
  | { kind: "no_match" };

/** NFKC + casefold + gộp khoảng trắng, kèm bảng vị trí về chuỗi gốc. */
function normalizeWithMap(text: string): { norm: string; map: number[] } {
  let norm = "";
  const map: number[] = [];
  let pendingSpace = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (/\s/u.test(ch)) { pendingSpace = norm.length > 0; continue; }
    if (pendingSpace) { norm += " "; map.push(i); pendingSpace = false; }
    const piece = ch.normalize("NFKC").toLowerCase();
    for (const unit of piece) { norm += unit; map.push(i); }
  }
  return { norm, map };
}

export function normalizeText(text: string): string {
  return normalizeWithMap(text).norm;
}

function locateQuote(source: string, quote: string): CitedSpan {
  const { norm, map } = normalizeWithMap(source);
  const needle = normalizeText(quote);
  const at = needle ? norm.indexOf(needle) : -1;
  if (at < 0) return { kind: "quote_missing" };
  return { kind: "quote", start: map[at], end: map[at + needle.length - 1] + 1 };
}

const STOPWORDS = new Set([
  "the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "has", "have", "not", "may", "can",
  "của", "và", "là", "có", "các", "cho", "với", "được", "này", "khi", "một", "những", "trong", "theo", "không",
  "cần", "nếu", "để", "từ", "đã", "về", "hoặc", "thì", "như", "luồng",
]);

function tokens(text: string): string[] {
  const out: string[] = [];
  for (const match of text.replace(CITATION, " ").normalize("NFKC").toLowerCase().matchAll(/[\p{L}\p{N}_]+/gu)) {
    const token = match[0];
    if ((token.length >= 3 || /\d/u.test(token)) && !STOPWORDS.has(token) && !out.includes(token)) out.push(token);
  }
  return out;
}

function sourceSentences(source: string): [number, number][] {
  const spans: [number, number][] = [];
  const re = /(?<=[.!?;])\s+|\n+/gu;
  let start = 0;
  const push = (left: number, right: number) => {
    while (left < right && /\s/u.test(source[left])) left++;
    while (right > left && /\s/u.test(source[right - 1])) right--;
    if (left < right) spans.push([left, right]);
  };
  for (const match of source.matchAll(re)) { push(start, match.index!); start = match.index! + match[0].length; }
  push(start, source.length);
  return spans;
}

/**
 * Có quote: tìm đúng quote (sau chuẩn hóa) trong text nguồn, không thấy thì báo `quote_missing`.
 * Không quote (BriefResult v1): gợi ý câu nguồn trùng nhiều từ nhất với claim; cần ít nhất 2 từ
 * chung. Gợi ý theo trùng từ không chứng minh câu đó hỗ trợ claim.
 */
export function locateCitedSpan(source: string, claimText: string, quote: string | null): CitedSpan {
  if (quote !== null) return locateQuote(source, quote);
  const claimTokens = tokens(claimText);
  if (claimTokens.length === 0) return { kind: "no_match" };
  let best: { start: number; end: number; shared: string[] } | null = null;
  for (const [start, end] of sourceSentences(source)) {
    const sentence = new Set(tokens(source.slice(start, end)));
    const shared = claimTokens.filter(token => sentence.has(token));
    if (shared.length >= 2 && (!best || shared.length > best.shared.length)) best = { start, end, shared };
  }
  return best ? { kind: "overlap", ...best, claimTokens: claimTokens.length } : { kind: "no_match" };
}
