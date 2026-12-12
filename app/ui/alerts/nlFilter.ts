// Mô hình thuần cho bộ lọc đã dịch từ câu hỏi tự nhiên (issue #195): chip hiển thị, xóa, sửa số.
// Không gọi mạng; trường và giới hạn khớp llm/schemas/alert-filter.v1.schema.json.

export type TimeUnit = "minutes" | "hours" | "days";

export interface AlertFilter {
  priority?: string[];
  case_status?: string[];
  brief_status?: string[];
  proto?: string[];
  service?: string[];
  score_min?: number;
  score_max?: number;
  created_within?: { amount: number; unit: TimeUnit };
  limit?: number;
}

export type ListField = "priority" | "case_status" | "brief_status" | "proto" | "service";
export type NumberField = "score_min" | "score_max" | "limit" | "created_within";

export const LIST_FIELDS: ListField[] = ["priority", "case_status", "brief_status", "proto", "service"];

export const FIELD_LABELS: Record<ListField | NumberField, string> = {
  priority: "Priority",
  case_status: "Case",
  brief_status: "Tóm tắt",
  proto: "Proto",
  service: "Service",
  score_min: "Score ≥",
  score_max: "Score ≤",
  limit: "Tối đa",
  created_within: "Tạo trong",
};

const BRIEF_LABELS: Record<string, string> = {
  not_requested: "chưa yêu cầu",
  pending: "đang chờ",
  ready: "đã có",
  failed: "lỗi",
};

export const UNIT_LABELS: Record<TimeUnit, string> = { minutes: "phút", hours: "giờ", days: "ngày" };

export interface ListChip {
  kind: "list";
  id: string;
  field: ListField;
  value: string;
  label: string;
}

export interface NumberChip {
  kind: "number";
  id: string;
  field: NumberField;
  value: number;
  label: string;
}

export type FilterChip = ListChip | NumberChip;

function valueLabel(field: ListField, value: string): string {
  if (field === "brief_status") return BRIEF_LABELS[value] ?? value;
  if (field === "service" && value === "-") return "- (không xác định)";
  return value;
}

export function filterToChips(filter: AlertFilter): FilterChip[] {
  const chips: FilterChip[] = [];
  for (const field of LIST_FIELDS) {
    for (const value of filter[field] ?? []) {
      chips.push({ kind: "list", id: `${field}:${value}`, field, value, label: `${FIELD_LABELS[field]}: ${valueLabel(field, value)}` });
    }
  }
  if (filter.score_min !== undefined) {
    chips.push({ kind: "number", id: "score_min", field: "score_min", value: filter.score_min, label: FIELD_LABELS.score_min });
  }
  if (filter.score_max !== undefined) {
    chips.push({ kind: "number", id: "score_max", field: "score_max", value: filter.score_max, label: FIELD_LABELS.score_max });
  }
  if (filter.created_within) {
    const w = filter.created_within;
    chips.push({ kind: "number", id: "created_within", field: "created_within", value: w.amount,
      label: `${FIELD_LABELS.created_within} (${UNIT_LABELS[w.unit]})` });
  }
  if (filter.limit !== undefined) {
    chips.push({ kind: "number", id: "limit", field: "limit", value: filter.limit, label: FIELD_LABELS.limit });
  }
  return chips;
}

// Xóa một chip: bỏ giá trị khỏi danh sách (danh sách rỗng thì bỏ cả trường) hoặc bỏ trường số.
export function removeChip(filter: AlertFilter, chip: FilterChip): AlertFilter {
  const next: AlertFilter = { ...filter };
  if (chip.kind === "list") {
    const rest = (filter[chip.field] ?? []).filter((v) => v !== chip.value);
    if (rest.length > 0) next[chip.field] = rest;
    else delete next[chip.field];
  } else {
    delete next[chip.field];
  }
  return next;
}

// Sửa giá trị số; giá trị ngoài miền của schema trả null để UI báo lỗi thay vì gửi đi.
export function setNumber(filter: AlertFilter, field: NumberField, raw: string): AlertFilter | null {
  const value = Number(raw);
  if (raw.trim() === "" || !Number.isFinite(value)) return null;
  if (field === "score_min" || field === "score_max") {
    if (value < 0 || value > 1) return null;
    return { ...filter, [field]: value };
  }
  if (!Number.isInteger(value)) return null;
  if (field === "limit") {
    if (value < 1 || value > 200) return null;
    return { ...filter, limit: value };
  }
  const unit = filter.created_within?.unit ?? "hours";
  const minutes = { minutes: 1, hours: 60, days: 1440 }[unit] * value;
  if (value < 1 || minutes > 30 * 1440) return null;
  return { ...filter, created_within: { amount: value, unit } };
}

export function isEmptyFilter(filter: AlertFilter): boolean {
  return Object.keys(filter).filter((k) => k !== "limit").length === 0;
}
