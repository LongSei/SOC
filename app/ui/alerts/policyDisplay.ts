/**
 * Hiển thị theo policy (audit v1.0.0-A-ui-safety-audit, mục C1/C2).
 * binary-review chỉ có hai kết quả có alert: gắn cờ cần xem xét (enum Medium) hoặc Unscored.
 * High/Critical chưa bật, nên UI không được trình bày Medium như một bậc giữa trên thang nhiều bậc.
 */
export const isBinaryReview = (policyVersion?: string | null): boolean =>
  !!policyVersion && policyVersion.toLowerCase().includes("binary-review");

export const REVIEW_REQUIRED_LABEL = "Cần xem xét";

export const SCORE_HINT = "Score xếp hạng của model, không phải xác suất hay độ chắc chắn.";
