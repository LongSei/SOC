// Logic thuần cho thông báo (toast) khi brief LLM lỗi. Không gọi mạng, không retry, không đổi alert.
// Phát hiện alert chuyển brief_status sang failed giữa hai lần polling và gộp khi lỗi dồn dập.
// Có phân trang ("Tải thêm"): alert lần đầu thấy qua trang mới không phải "vừa lỗi" trừ khi alert được tạo sau
// lần polling trước. Dùng created_at_ms (không đổi) thay vì updated_at_ms: đổi case_status cũng cập nhật updated_at_ms.

export const BRIEF_TOAST_CONFIG = {
  /** Toast tự ẩn sau khoảng này (ms), trừ khi đang hover hoặc focus. */
  autoHideMs: 10_000,
  /** Cửa sổ đếm lỗi để gộp (ms). */
  burstWindowMs: 30_000,
  /** Quá số lỗi này trong cửa sổ thì gộp thành một toast "N brief lỗi gần đây". */
  burstThreshold: 3,
  /** Số toast hiện cùng lúc tối đa; bỏ toast cũ nhất khi vượt. */
  maxVisible: 4,
  /**
   * Alert lần đầu thấy đã failed chỉ là lỗi mới khi created_at_ms >= (mốc lần polling trước - khoảng này).
   * Bù độ lệch giữa lúc backend đọc danh sách alert và lúc lấy mốc thời gian của cùng lần polling.
   */
  firstSeenSlackMs: 2_000,
} as const;

export type BriefToastConfig = { [K in keyof typeof BRIEF_TOAST_CONFIG]: number };

export type BriefStatusSnapshot = Record<string, string>;

export interface AlertBriefState {
  alert_id: string;
  brief_status: string;
  /**
   * Thời điểm backend tạo alert (ms, đồng hồ backend). Không đổi theo case_status hay brief_status, nên alert cũ
   * vừa được analyst đổi case_status rồi hiện ra qua "Tải thêm" không bị coi là vừa lỗi.
   */
  created_at_ms?: number;
}

export interface FailureTransition {
  /** null ở lần tải đầu: chưa có trạng thái trước đó. */
  initialFailed: number | null;
  /**
   * Lỗi mới kể từ lần polling trước: alert đã biết ở trạng thái khác failed nay failed, hoặc alert lần đầu
   * thấy đã failed và được tạo sau mốc lần polling trước (created_at_ms).
   */
  newlyFailed: string[];
  /** Alert lần đầu thấy (thường qua "Tải thêm" hoặc trượt vào cửa sổ đã tải) đã failed từ trước: không bật toast. */
  firstSeenFailed: string[];
  /** Mọi alert đã biết (gộp qua các lần polling), để alert rời rồi quay lại cửa sổ đã tải không bị coi là mới. */
  snapshot: BriefStatusSnapshot;
}

export interface TransitionOptions {
  /**
   * Mốc (ms, đồng hồ backend) của lần polling trước. null hoặc bỏ trống: alert lần đầu thấy không bao giờ là lỗi mới.
   */
  sinceMs?: number | null;
}

/**
 * Mốc polling theo đồng hồ backend: timestamp_ms của /api/v1/status khi có và là số hữu hạn; không thì null
 * (status lỗi hoặc thiếu trường). Người gọi giữ mốc cũ khi nhận null, không thay bằng đồng hồ client.
 */
export function backendPollMs(status: { timestamp_ms?: unknown } | null | undefined): number | null {
  const value = status?.timestamp_ms;
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/** Mốc dùng cho lần polling sau: mốc mới nếu có, không thì giữ mốc cũ. */
export function nextPollMark(previous: number | null, current: number | null): number | null {
  return current ?? previous;
}

export function snapshotStatuses(alerts: readonly AlertBriefState[]): BriefStatusSnapshot {
  const snapshot: BriefStatusSnapshot = {};
  for (const alert of alerts) snapshot[alert.alert_id] = alert.brief_status;
  return snapshot;
}

/**
 * So trạng thái brief giữa hai lần polling. Lần đầu (prev = null) chỉ đếm số alert đã failed sẵn,
 * không coi là chuyển trạng thái. Sau đó lỗi mới chỉ gồm:
 * - alert đã biết với trạng thái khác failed nay failed;
 * - alert lần đầu thấy đã failed và created_at_ms >= sinceMs - firstSeenSlackMs (alert sinh ra sau lần polling
 *   trước, nên lỗi chắc chắn xảy ra sau mốc đó).
 * Alert lần đầu thấy được tạo từ trước (ví dụ trang 2 sau "Tải thêm") chỉ được ghi nhận, không bật toast, kể cả
 * khi updated_at_ms mới (đổi case_status cũng cập nhật updated_at_ms nên không dùng được làm mốc lỗi brief).
 */
export function detectFailedTransitions(prev: BriefStatusSnapshot | null,
                                        alerts: readonly AlertBriefState[],
                                        options: TransitionOptions = {},
                                        config: BriefToastConfig = BRIEF_TOAST_CONFIG): FailureTransition {
  const current = snapshotStatuses(alerts);
  if (prev === null) {
    return {
      initialFailed: alerts.filter(a => a.brief_status === "failed").length,
      newlyFailed: [], firstSeenFailed: [], snapshot: current,
    };
  }
  const since = options.sinceMs ?? null;
  const newlyFailed: string[] = [];
  const firstSeenFailed: string[] = [];
  for (const alert of alerts) {
    if (alert.brief_status !== "failed") continue;
    if (Object.prototype.hasOwnProperty.call(prev, alert.alert_id)) {
      if (prev[alert.alert_id] !== "failed") newlyFailed.push(alert.alert_id);
      continue;
    }
    const created = alert.created_at_ms;
    const failedSincePoll = since !== null && typeof created === "number" && Number.isFinite(created)
      && created >= since - config.firstSeenSlackMs;
    (failedSincePoll ? newlyFailed : firstSeenFailed).push(alert.alert_id);
  }
  return { initialFailed: null, newlyFailed, firstSeenFailed, snapshot: { ...prev, ...current } };
}

/** Nguồn của số tổng trong toast lúc mở trang. */
export type InitialSummaryScope = "backend" | "loaded";

export interface InitialSummary {
  count: number;
  scope: InitialSummaryScope;
  /** Số alert failed trong các alert đã tải (bằng count khi scope = "loaded"). */
  loaded: number;
}

/**
 * Số tổng cho toast lúc mở trang: dùng số đếm backend (/alerts/count, brief_status failed) khi có;
 * chưa có thì chỉ là số trong các alert đã tải và nội dung toast ghi rõ điều đó.
 */
export function initialFailedSummary(loadedFailed: number, backendFailed: number | null | undefined): InitialSummary {
  if (typeof backendFailed === "number" && Number.isFinite(backendFailed) && backendFailed >= 0) {
    return { count: backendFailed, scope: "backend", loaded: loadedFailed };
  }
  return { count: loadedFailed, scope: "loaded", loaded: loadedFailed };
}

export type BriefToast =
  | { id: string; kind: "single"; alertId: string; errorCode: string | null; updatedAt: number; viewError?: string }
  | { id: string; kind: "group"; count: number; updatedAt: number }
  | { id: string; kind: "initial"; count: number; scope?: InitialSummaryScope; loaded?: number; updatedAt: number };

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

/** Số thuần được hiểu là số trong các alert đã tải (scope "loaded"). */
export function addInitialSummary(state: BriefToastState, summary: number | InitialSummary, now: number,
                                  config: BriefToastConfig = BRIEF_TOAST_CONFIG): BriefToastState {
  const { count, scope, loaded } = typeof summary === "number"
    ? { count: summary, scope: "loaded" as const, loaded: summary }
    : summary;
  if (count <= 0) return state;
  const seq = state.seq + 1;
  const toast: BriefToast = { id: `initial-${seq}`, kind: "initial", count, scope, loaded, updatedAt: now };
  return { ...state, seq, toasts: cap([...state.toasts, toast], config) };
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

/**
 * Nút "Xem alert" không mở được alert (lỗi mạng hoặc không tìm thấy): giữ toast và ghi lỗi ngắn trên toast đó,
 * thay vì đóng toast rồi im lặng. Cập nhật updatedAt để toast hẹn giờ ẩn lại từ đầu.
 */
export function markViewError(state: BriefToastState, id: string, message: string, now: number): BriefToastState {
  if (!state.toasts.some(t => t.id === id && t.kind === "single")) return state;
  return {
    ...state,
    toasts: state.toasts.map(t => (t.id === id && t.kind === "single" ? { ...t, viewError: message, updatedAt: now } : t)),
  };
}

/** Lỗi ngắn hiển thị trên toast khi không mở được alert. */
export const VIEW_ALERT_ERROR = "Không mở được alert này; tìm alert trên bảng hoặc tải lại trang.";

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
  const tail = "Các alert vẫn được lưu; mở bằng nút Failed trên bảng để xem mã lỗi và dữ liệu flow.";
  if (toast.scope === "backend") {
    const loaded = toast.loaded ?? toast.count;
    const part = loaded < toast.count
      ? ` (${loaded} trong các alert đã tải; bấm Tải thêm để xem phần còn lại)`
      : "";
    return `${toast.count} alert có brief lỗi${part}. ${tail}`;
  }
  return `${toast.count} alert có brief lỗi trong các alert đã tải. ${tail}`;
}
