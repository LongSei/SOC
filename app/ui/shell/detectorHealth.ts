// Banner chế độ suy giảm (F13, report kiến trúc v1.0.0 mục 7.3). Hàm thuần để test bằng node:test.
// Chỉ hiển thị trạng thái do backend đọc từ monitor-status.v1; không đổi priority, score hay alert.

export interface DetectorHealth {
  available: boolean;
  degraded: boolean | null;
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

export const DEGRADED_TITLE = "Detector suy giảm: rủi ro bỏ sót tăng";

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

// null = không hiện banner. Chỉ hiện khi backend báo degraded === true (không suy ra từ thiếu dữ liệu).
export function degradedBanner(health: DetectorHealth | null | undefined): DegradedBannerModel | null {
  if (!health || health.available !== true || health.degraded !== true) return null;
  const stale = health.stale === true;
  const when = health.run_finished_at ? `${health.run_finished_at} (${formatAge(health.run_age_s)})` : formatAge(health.run_age_s);
  return {
    title: health.title || DEGRADED_TITLE,
    reason: "TTL lệch so với lúc train (kênh ttl_drift của monitor theo lô).",
    lastRun: `Lần chạy monitor gần nhất: ${when}${stale ? "; số liệu đã cũ, chờ lần chạy mới" : ""}.`,
    guidance: "Alert đã có giữ nguyên priority và score. \"Not flagged\" không có nghĩa là an toàn.",
    runbookUrl: safeRunbookUrl(health.runbook_url),
    stale,
  };
}
