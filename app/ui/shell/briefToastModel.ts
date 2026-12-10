// Logic thuần cho thông báo (toast) khi brief LLM lỗi. Không gọi mạng, không retry, không đổi alert.
// Phát hiện alert chuyển brief_status sang failed giữa hai lần polling và gộp khi lỗi dồn dập.

export const BRIEF_TOAST_CONFIG = {
  /** Toast tự ẩn sau khoảng này (ms), trừ khi đang hover hoặc focus. */
  autoHideMs: 10_000,
  /** Cửa sổ đếm lỗi để gộp (ms). */
  burstWindowMs: 30_000,
  /** Quá số lỗi này trong cửa sổ thì gộp thành một toast "N brief lỗi gần đây". */
  burstThreshold: 3,
  /** Số toast hiện cùng lúc tối đa; bỏ toast cũ nhất khi vượt. */
  maxVisible: 4,
} as const;

export type BriefToastConfig = { [K in keyof typeof BRIEF_TOAST_CONFIG]: number };

export type BriefStatusSnapshot = Record<string, string>;

export interface AlertBriefState {
  alert_id: string;
  brief_status: string;
}

export interface FailureTransition {
  /** null ở lần tải đầu: chưa có trạng thái trước đó. */
  initialFailed: number | null;
  /** Alert chuyển sang failed (hoặc mới xuất hiện đã failed) kể từ lần polling trước. */
  newlyFailed: string[];
  snapshot: BriefStatusSnapshot;
}

export function snapshotStatuses(alerts: readonly AlertBriefState[]): BriefStatusSnapshot {
  const snapshot: BriefStatusSnapshot = {};
  for (const alert of alerts) snapshot[alert.alert_id] = alert.brief_status;
  return snapshot;
}

/**
 * So trạng thái brief giữa hai lần polling. Lần đầu (prev = null) chỉ đếm số alert đã failed sẵn,
 * không coi là chuyển trạng thái. Sau đó, alert đã thấy với trạng thái khác failed nay failed, hoặc
 * alert mới xuất hiện đã failed, được tính là lỗi mới.
 */
export function detectFailedTransitions(prev: BriefStatusSnapshot | null,
                                        alerts: readonly AlertBriefState[]): FailureTransition {
  const snapshot = snapshotStatuses(alerts);
  if (prev === null) {
    return { initialFailed: alerts.filter(a => a.brief_status === "failed").length, newlyFailed: [], snapshot };
  }
  const newlyFailed = alerts
    .filter(a => a.brief_status === "failed" && prev[a.alert_id] !== "failed")
    .map(a => a.alert_id);
  return { initialFailed: null, newlyFailed, snapshot };
}

export type BriefToast =
  | { id: string; kind: "single"; alertId: string; errorCode: string | null; updatedAt: number }
  | { id: string; kind: "group"; count: number; updatedAt: number }
  | { id: string; kind: "initial"; count: number; updatedAt: number };

export interface BriefToastState {
  toasts: BriefToast[];
  /** Thời điểm các lỗi gần đây (ms), dùng để quyết định gộp. */
  recent: number[];
  /** Người dùng đóng toast gộp: không mở toast gộp mới trước thời điểm này, lỗi vẫn được đếm. */
  groupMutedUntil: number;
  seq: number;
}

export const EMPTY_TOAST_STATE: BriefToastState = { toasts: [], recent: [], groupMutedUntil: 0, seq: 0 };

export interface FailureInfo {
  alertId: string;
  errorCode: string | null;
}

const cap = (toasts: BriefToast[], config: BriefToastConfig) =>
  toasts.length > config.maxVisible ? toasts.slice(toasts.length - config.maxVisible) : toasts;

export function addInitialSummary(state: BriefToastState, count: number, now: number,
                                  config: BriefToastConfig = BRIEF_TOAST_CONFIG): BriefToastState {
  if (count <= 0) return state;
  const seq = state.seq + 1;
  return { ...state, seq, toasts: cap([...state.toasts, { id: `initial-${seq}`, kind: "initial", count, updatedAt: now }], config) };
}

/**
 * Thêm lỗi mới. Nếu tổng lỗi trong cửa sổ vượt ngưỡng: gộp các toast lẻ trong cửa sổ vào một toast
 * "N brief lỗi gần đây" (cập nhật nếu đang hiện). Ngược lại mỗi lỗi một toast lẻ.
 */
export function addFailures(state: BriefToastState, failures: readonly FailureInfo[], now: number,
                            config: BriefToastConfig = BRIEF_TOAST_CONFIG): BriefToastState {
  if (failures.length === 0) return state;
  const windowStart = now - config.burstWindowMs;
  const recent = [...state.recent.filter(t => t >= windowStart), ...failures.map(() => now)];
  let seq = state.seq;
  if (recent.length > config.burstThreshold) {
    const existing = state.toasts.find((t): t is Extract<BriefToast, { kind: "group" }> => t.kind === "group");
    const folded = state.toasts.filter(t => t.kind === "single" && t.updatedAt >= windowStart).length;
    const rest = state.toasts.filter(t => t.kind !== "group" && !(t.kind === "single" && t.updatedAt >= windowStart));
    if (existing) {
      const group = { ...existing, count: existing.count + folded + failures.length, updatedAt: now };
      return { ...state, recent, toasts: cap([...rest, group], config) };
    }
    if (now < state.groupMutedUntil) {
      // Đã đóng toast gộp gần đây: không mở lại, chỉ đếm. Bảng alert vẫn hiện "Failed".
      return { ...state, recent, toasts: rest };
    }
    seq += 1;
    const group: BriefToast = { id: `group-${seq}`, kind: "group", count: recent.length, updatedAt: now };
    return { ...state, recent, seq, toasts: cap([...rest, group], config) };
  }
  const singles: BriefToast[] = failures.map(f => {
    seq += 1;
    return { id: `single-${seq}`, kind: "single", alertId: f.alertId, errorCode: f.errorCode, updatedAt: now };
  });
  return { ...state, recent, seq, toasts: cap([...state.toasts, ...singles], config) };
}

export function dismissToast(state: BriefToastState, id: string, now: number,
                             config: BriefToastConfig = BRIEF_TOAST_CONFIG): BriefToastState {
  const target = state.toasts.find(t => t.id === id);
  if (!target) return state;
  const groupMutedUntil = target.kind === "group" ? now + config.burstWindowMs : state.groupMutedUntil;
  return { ...state, groupMutedUntil, toasts: state.toasts.filter(t => t.id !== id) };
}

/** Ẩn khỏi danh sách khi hết giờ, khác đóng tay: không chặn toast gộp sau đó. */
export function expireToast(state: BriefToastState, id: string): BriefToastState {
  return state.toasts.some(t => t.id === id) ? { ...state, toasts: state.toasts.filter(t => t.id !== id) } : state;
}

export function shortAlertId(alertId: string): string {
  return alertId.length > 16 ? `${alertId.slice(0, 12)}...` : alertId;
}

/** Nội dung tiếng Việt của toast. Không nêu score, không ngụ ý an toàn, không hứa tự thử lại. */
export function toastMessage(toast: BriefToast, config: BriefToastConfig = BRIEF_TOAST_CONFIG): string {
  if (toast.kind === "single") {
    return `Brief cho alert ${shortAlertId(toast.alertId)} lỗi (mã ${toast.errorCode || "không có"}). `
      + "Alert vẫn được lưu; xem trực tiếp dữ liệu flow.";
  }
  if (toast.kind === "group") {
    return `${toast.count} brief lỗi gần đây (gộp khi quá ${config.burstThreshold} lỗi trong ${Math.round(config.burstWindowMs / 1000)} giây). `
      + "Các alert vẫn được lưu; mở từng alert bằng nút Failed trên bảng để xem mã lỗi và dữ liệu flow.";
  }
  return `${toast.count} alert có brief lỗi. Các alert vẫn được lưu; mở bằng nút Failed trên bảng để xem mã lỗi và dữ liệu flow.`;
}
