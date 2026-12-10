/** Presentation only: exact core prefixes; never infer ML state from model prose. */
const coreStatements = [
  // Medium (mức gắn cờ duy nhất của binary-review) không gọi là "trung bình"; câu cũ giữ để tách brief đã lưu.
  "Mô hình gắn cờ luồng này cần xem xét (Review Required).",
  ...["khẩn cấp", "cao", "trung bình", "thấp"].map(
    priority => `Mô hình gắn cờ luồng này cần xem xét, mức ưu tiên ${priority}.`,
  ),
  "Mô hình chưa gắn cờ luồng này; cần đối chiếu thêm ngữ cảnh để đánh giá.",
  "Luồng này chưa có kết quả phân loại đầy đủ để kết luận.",
];

export function splitBriefSummary(summary: string): { core: string | null; body: string } {
  const core = coreStatements.find(prefix => summary.startsWith(prefix)
    && (summary.length === prefix.length || /\s/u.test(summary[prefix.length])));
  // Preserve the original body including whitespace; unknown prefixes stay intact.
  return core ? { core, body: summary.slice(core.length) } : { core: null, body: summary };
}

export function summaryParts(text: string): { text: string; emphasized: boolean }[] {
  // Only typographic emphasis of existing packet/byte values. No severity judgement,
  // unit conversion, markdown/HTML parsing, or highlighting inside citation IDs.
  return text.split(/(\[[^\[\]\n]+\])/u).flatMap(part => {
    if (/^\[[^\[\]\n]+\]$/u.test(part)) return [{ text: part, emphasized: false }];
    const pattern = /(?<![\p{L}\p{N}_#])\d+(?:[.,]\d+)*\s+(?:gói(?:\s+tin)?|bytes?|packets?)(?![\p{L}\p{N}_])/giu;
    const chunks: { text: string; emphasized: boolean }[] = [];
    let start = 0;
    for (const match of part.matchAll(pattern)) {
      const offset = match.index!;
      if (offset > start) chunks.push({ text: part.slice(start, offset), emphasized: false });
      chunks.push({ text: match[0], emphasized: true });
      start = offset + match[0].length;
    }
    if (start < part.length) chunks.push({ text: part.slice(start), emphasized: false });
    return chunks;
  });
}
