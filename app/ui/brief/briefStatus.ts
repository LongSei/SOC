/**
 * Huy hiệu trạng thái brief: brief đến từ đâu và đáng tin đến đâu.
 *
 * Chỉ đọc trường có trong BriefResult v1 (status, error_code, model_version, prompt_version,
 * created_at_ms) và vài trường ĐỀ XUẤT tùy chọn (chưa có trong contract) khi producer gửi:
 * `brief_source`, `fallback_reason`, `claims_proposed`, `claims_kept`, `claims_dropped`,
 * `dropped_by_reason`. Thiếu trường thì nói rõ là thiếu, không suy đoán.
 *
 * Huy hiệu mô tả cách brief được tạo. Nó không phải mức xác nhận sự cố, không nêu score và
 * không đổi priority. Module không import gì để test node chạy được sau khi transpile.
 */

/** `pending`/`none`: chưa có BriefResult, suy từ `brief_status` của Alert (enum sẵn có, không đổi contract). */
export type BriefOrigin = "llm" | "deterministic" | "mock" | "failure" | "unknown" | "pending" | "none";

export interface ReasonView { code: string; label: string }

export interface GuardView {
  available: boolean;
  dropped: number | null;
  proposed: number | null;
  kept: number | null;
  byReason: [string, number][];
  note: string;
}

export interface BriefStatusView {
  origin: BriefOrigin;
  originLabel: string;
  trustNote: string;
  /** `field`: từ trường `brief_source` đề xuất; `model_version`: suy từ tên model; `alert`: từ Alert.brief_status. */
  originBasis: "status" | "field" | "model_version" | "none" | "alert";
  reason: ReasonView | null;
  guard: GuardView;
  createdAt: string | null;
  modelVersion: string | null;
  promptVersion: string | null;
}

export const STATUS_DISCLAIMER =
  "Huy hiệu chỉ cho biết cách brief được tạo, không phải mức xác nhận sự cố. "
  + "Priority và score do hệ thống ML/policy gán; brief không thay đổi chúng.";

const ORIGIN_TEXT: Record<BriefOrigin, [string, string]> = {
  llm: ["LLM - Gemini (theo model version)",
    "Do LLM viết, đã qua kiểm tra schema/citation bằng code. Kiểm tra code không chứng minh claim đúng nghĩa; tự đối chiếu nguồn."],
  deterministic: ["Tất định (fallback, không gọi LLM)",
    "Ghép theo mẫu cố định từ bằng chứng đã truy hồi, không dùng LLM. Đây là mẫu, không phải phân tích."],
  mock: ["MOCK / STUB - chưa gọi LLM thật",
    "Nội dung giả lập để kiểm tích hợp, không dùng làm kết luận điều tra."],
  failure: ["Không có brief (tạo brief thất bại)",
    "Không có nội dung brief để dựa vào. Alert vẫn được giữ; xem xét thủ công."],
  unknown: ["Chưa xác định nguồn sinh brief",
    "Không xác định được brief do LLM hay tất định; đối xử như nội dung chưa kiểm."],
  pending: ["Đang tạo",
    "Brief chưa có: job đang chờ hoặc đang xử lý. Alert đã được lưu và xem được ngay; không cần chờ brief để xem dữ liệu flow."],
  none: ["Không có brief (chưa yêu cầu / không định tuyến LLM)",
    "Alert không có job brief (vd Unscored hoặc worker brief tắt). Alert vẫn được giữ; xem trực tiếp dữ liệu flow."],
};

const REASONS: Record<string, string> = {
  ERR_LLM_TIMEOUT: "LLM quá thời gian chờ (timeout)",
  ERR_LLM_TIMEOUT_INJECTED: "Timeout giả lập của demo (lỗi cố ý)",
  ERR_LLM_DEADLINE_EXCEEDED: "Hết hạn xử lý của job",
  ERR_LLM_NETWORK: "Lỗi mạng khi gọi LLM",
  ERR_LLM_BUDGET_EXCEEDED: "Hết ngân sách gọi LLM",
  ERR_LLM_CONFIG: "LLM chưa được cấu hình",
  ERR_LLM_EMPTY: "LLM trả về rỗng",
  ERR_LLM_INCOMPLETE: "Output LLM không hoàn tất (bị cắt hoặc bị chặn)",
  ERR_LLM_RESPONSE: "Phản hồi LLM không đọc được",
  ERR_LLM_RESPONSE_SIZE: "Phản hồi LLM vượt giới hạn kích thước",
  ERR_LLM_INPUT_SCHEMA: "Đầu vào BriefJob sai schema",
  ERR_LLM_INPUT_SIZE: "Đầu vào vượt giới hạn kích thước",
  ERR_LLM_OUTPUT_SCHEMA: "Output LLM sai schema",
  ERR_LLM_CITATION: "Citation trong output LLM không hợp lệ",
  ERR_LLM_UNSUPPORTED_STEP: "Bước xử lý không có trong guidance đã review",
  ERR_LLM_DUPLICATE_STEP: "Bước xử lý bị lặp",
  ERR_RETRIEVAL_NO_EVIDENCE: "Không truy hồi được bằng chứng",
  ERR_RETRIEVAL_NO_GUIDANCE: "Bằng chứng truy hồi không có guidance",
  ERR_RETRIEVAL_FAILED: "Truy hồi lỗi",
  ERR_WORKER_EXCEPTION: "Worker gặp lỗi ngoài dự kiến",
  ERR_WORKER_ID_MISMATCH: "Kết quả không khớp ID của job",
  // Lý do fallback của RAG lab (llm/lab/generation.py), khi producer gửi `fallback_reason`.
  offline_no_llm: "Chạy offline, không gọi LLM",
  budget_max_calls: "Hết số lần gọi LLM cho phép",
  malformed_json: "Output LLM không phải JSON hợp lệ",
  schema_invalid: "Output LLM sai schema",
  all_claims_dropped: "Guard loại toàn bộ claim của LLM",
};

/** Mã guard của D: output bị chặn vì khẳng định không có căn cứ trong input. */
const GUARD_PREFIX = "ERR_LLM_";
const GUARD_SUFFIXES = ["_ASSERTION", "_INTERPRETATION", "_CHARACTERIZATION", "_UNIT", "_INCIDENT", "_IP"];

export function describeReason(code: string): ReasonView {
  if (REASONS[code]) return { code, label: REASONS[code] };
  const http = /^ERR_LLM_HTTP_(\d{3})$/u.exec(code);
  if (http) return { code, label: `Nhà cung cấp LLM trả HTTP ${http[1]}` };
  if (code.startsWith(GUARD_PREFIX) && GUARD_SUFFIXES.some(suffix => code.endsWith(suffix))) {
    return { code, label: "Guard của D chặn output LLM (khẳng định không có căn cứ trong input)" };
  }
  if (/^provider_exception:/u.test(code)) return { code, label: "Lỗi adapter nhà cung cấp LLM" };
  return { code, label: "Mã lỗi chưa có mô tả trong UI" };
}

function count(value: unknown): number | null {
  return typeof value === "number" && Number.isInteger(value) && value >= 0 ? value : null;
}

function text(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value.trim() : null;
}

function guardView(extra: Record<string, unknown>, origin: BriefOrigin): GuardView {
  const proposed = count(extra.claims_proposed);
  const kept = count(extra.claims_kept);
  let dropped = count(extra.claims_dropped);
  if (dropped === null && proposed !== null && kept !== null && kept <= proposed) dropped = proposed - kept;
  const byReason: [string, number][] = [];
  if (extra.dropped_by_reason && typeof extra.dropped_by_reason === "object" && !Array.isArray(extra.dropped_by_reason)) {
    for (const [reason, value] of Object.entries(extra.dropped_by_reason as Record<string, unknown>)) {
      const n = count(value);
      if (n !== null && n > 0) byReason.push([reason, n]);
    }
    byReason.sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  }
  if (dropped !== null) {
    return { available: true, dropped, proposed, kept, byReason,
      note: "Số claim bị guard loại do producer báo; claim bị loại không hiển thị trong brief." };
  }
  const note = origin === "llm"
    ? "Không có số đếm theo claim (BriefResult v1 chưa có trường này). Worker runtime hiện loại cả brief khi một kiểm tra không qua, không loại từng claim."
    : "Không có dữ liệu (BriefResult v1 chưa có trường này).";
  return { available: false, dropped: null, proposed, kept, byReason, note };
}

/** Thời điểm tạo dạng UTC cố định để không phụ thuộc múi giờ máy. */
export function formatCreatedAt(ms: unknown): string | null {
  if (typeof ms !== "number" || !Number.isFinite(ms) || ms <= 0) return null;
  const date = new Date(ms);
  if (Number.isNaN(date.getTime())) return null;
  return date.toISOString().replace("T", " ").replace(/\.\d{3}Z$/u, " UTC");
}

/** Provider OpenRouter (llm/openrouter.py) ghi model_version dạng `openrouter:<model>`, vd `openrouter:google/gemini-3.5-flash-lite`. */
const OPENROUTER = /^openrouter:(\S+)$/u;

function openRouterModel(modelVersion: string | null): string | null {
  return modelVersion ? OPENROUTER.exec(modelVersion)?.[1] ?? null : null;
}

const MOCK = /(^|[-_])(mock|stub|fake|fault)([-_]|$)/iu;
const DETERMINISTIC = /(^|[-_])(fallback|template|deterministic)([-_]|$)/iu;

/** `brief` là BriefResult v1 cùng các trường đề xuất tùy chọn (đọc như unknown). */
export function describeBriefStatus(brief: Record<string, unknown>): BriefStatusView {
  const modelVersion = text(brief.model_version);
  const promptVersion = text(brief.prompt_version);
  const declared = text(brief.brief_source)?.toLowerCase() ?? null;
  let origin: BriefOrigin;
  let originBasis: BriefStatusView["originBasis"];
  if (brief.status === "failure") {
    origin = "failure"; originBasis = "status";
  } else if (declared === "llm" || declared === "deterministic" || declared === "fallback") {
    origin = declared === "llm" ? "llm" : "deterministic"; originBasis = "field";
  } else if (modelVersion && MOCK.test(modelVersion)) {
    origin = "mock"; originBasis = "model_version";
  } else if (modelVersion && DETERMINISTIC.test(modelVersion)) {
    origin = "deterministic"; originBasis = "model_version";
  } else if (modelVersion?.startsWith("gemini-") || openRouterModel(modelVersion)) {
    origin = "llm"; originBasis = "model_version";
  } else {
    origin = "unknown"; originBasis = "none";
  }
  const reasonCode = origin === "failure" ? text(brief.error_code)
    : origin === "deterministic" ? text(brief.fallback_reason) ?? text(brief.error_code)
    : null;
  let [originLabel, trustNote] = ORIGIN_TEXT[origin];
  const viaOpenRouter = origin === "llm" ? openRouterModel(modelVersion) : null;
  if (viaOpenRouter) {
    originLabel = `LLM - OpenRouter, ${viaOpenRouter} (theo ${originBasis === "field" ? "brief_source" : "model version"})`;
  } else if (origin === "llm" && originBasis === "field" && !modelVersion?.startsWith("gemini-")) {
    originLabel = "LLM (theo brief_source)";
  }
  return {
    origin, originLabel, trustNote, originBasis,
    reason: reasonCode ? describeReason(reasonCode) : null,
    guard: guardView(brief, origin),
    createdAt: formatCreatedAt(brief.created_at_ms),
    modelVersion, promptVersion,
  };
}

/**
 * Trạng thái khi CHƯA có BriefResult, đọc từ `Alert.brief_status` (not_requested | pending | ready | failed).
 * Chỉ trả view cho `pending` và `not_requested`; `ready`/`failed` cần BriefResult nên trả null.
 */
export function describeAlertBriefStatus(alertBriefStatus: unknown): BriefStatusView | null {
  const origin: BriefOrigin | null = alertBriefStatus === "pending" ? "pending"
    : alertBriefStatus === "not_requested" ? "none" : null;
  if (!origin) return null;
  const [originLabel, trustNote] = ORIGIN_TEXT[origin];
  return {
    origin, originLabel, trustNote, originBasis: "alert", reason: null,
    guard: { available: false, dropped: null, proposed: null, kept: null, byReason: [], note: "Chưa có BriefResult." },
    createdAt: null, modelVersion: null, promptVersion: null,
  };
}
