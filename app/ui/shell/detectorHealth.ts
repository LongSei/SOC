// Banner chế độ suy giảm (F13, report kiến trúc v1.0.0 mục 7.3). Hàm thuần để test bằng node:test.
// Chỉ hiển thị trạng thái do backend đọc từ monitor-status.v1; không đổi priority, score hay alert.

export interface DetectorHealth {
  available: boolean;
  degraded: boolean | null;
  // true = file monitor thuộc đúng model backend đang phục vụ; false = model khác hoặc không ghi model.
  model_match: boolean | null;
  run_finished_at: string | null;
  run_age_s: number | null;
  stale: boolean | null;
  windows_evaluated: number | null;
  title: string | null;
  runbook_url: string | null;
}

export interface DegradedBannerModel {
  title: string;
  reason: string;
  lastRun: string;
  guidance: string;
  runbookUrl: string | null;
  stale: boolean;
}

// Dòng trung tính (không màu đỏ) khi trạng thái monitor không dùng được để kết luận.
export type DetectorNoticeKind = "model_mismatch" | "unavailable";

export interface DetectorNoticeModel {
  kind: DetectorNoticeKind;
  text: string;
  lastRun: string | null;
}

export const DEGRADED_TITLE = "Detector suy giảm: rủi ro bỏ sót tăng";
export const MODEL_MISMATCH_TEXT = "Trạng thái monitor thuộc model khác model đang chạy; không dùng để kết luận";
export const UNAVAILABLE_TEXT = "Không có trạng thái monitor hợp lệ; không suy ra detector ổn";

export function formatAge(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) {
    return "không rõ thời điểm";
  }
  if (seconds < 60) return "chưa tới 1 phút trước";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} phút trước`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} giờ trước`;
  return `${Math.floor(seconds / 86400)} ngày trước`;
}

function safeRunbookUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  return /^https?:\/\//i.test(url) ? url : null;
}

function runWhen(health: DetectorHealth): string {
  return health.run_finished_at ? `${health.run_finished_at} (${formatAge(health.run_age_s)})` : formatAge(health.run_age_s);
}

// null = không hiện banner đỏ. Chỉ hiện khi backend báo degraded === true VÀ model_match === true (không suy ra
// từ thiếu dữ liệu; trạng thái của model khác không nói gì về model đang chạy). File cũ nhưng hợp lệ vẫn giữ
// banner (như luật SocTTLDriftDegraded) và ghi rõ số liệu cũ.
export function degradedBanner(health: DetectorHealth | null | undefined): DegradedBannerModel | null {
  if (!health || health.available !== true || health.degraded !== true || health.model_match !== true) return null;
  const stale = health.stale === true;
  return {
    title: health.title || DEGRADED_TITLE,
    reason: "TTL lệch so với lúc train (kênh ttl_drift của monitor theo lô).",
    lastRun: `Lần chạy monitor gần nhất: ${runWhen(health)}${stale ? "; số liệu đã cũ, chờ lần chạy mới" : ""}.`,
    guidance: "Alert đã có giữ nguyên priority và score. \"Not flagged\" không có nghĩa là an toàn.",
    runbookUrl: safeRunbookUrl(health.runbook_url),
    stale,
  };
}

// Dòng trung tính khi không có banner đỏ nhưng cũng không được suy ra detector ổn:
// - available !== true (file thiếu/hỏng/sai schema/chưa cấu hình): UNAVAILABLE_TEXT;
// - file thuộc model khác (model_match !== true), kể cả khi degraded: MODEL_MISMATCH_TEXT;
// - file cũ (stale === true): UNAVAILABLE_TEXT.
// Không có detector_health (backend cũ, chưa tải xong): null. Đã có banner đỏ: null.
export function detectorNotice(health: DetectorHealth | null | undefined): DetectorNoticeModel | null {
  if (!health || degradedBanner(health)) return null;
  if (health.available !== true) return { kind: "unavailable", text: UNAVAILABLE_TEXT, lastRun: null };
  const lastRun = `Lần chạy monitor gần nhất: ${runWhen(health)}.`;
  if (health.model_match !== true) return { kind: "model_mismatch", text: MODEL_MISMATCH_TEXT, lastRun };
  if (health.stale === true) return { kind: "unavailable", text: UNAVAILABLE_TEXT, lastRun };
  return null;
}
