import React from "react";
import type { PriorityLevel } from "../types";
import { isBinaryReview, REVIEW_REQUIRED_LABEL } from "./policyDisplay";

export const PriorityBadge: React.FC<{ priority: PriorityLevel; policyVersion?: string }> = ({
  priority,
  policyVersion,
}) => {
  if (priority === "Medium" && isBinaryReview(policyVersion)) {
    return (
      <span
        className="inline-flex items-center px-2 py-0.5 rounded-ctl text-[11px] font-semibold bg-info-bg text-info border border-info-bd"
        title="Policy binary-review: model gắn cờ, cần analyst xem xét. Không phải mức trung bình trên thang nhiều bậc (giá trị API: Medium)."
      >
        {REVIEW_REQUIRED_LABEL}
      </span>
    );
  }
  switch (priority) {
    case "Critical":
      return (
        <span className="inline-flex items-center px-2 py-0.5 rounded-ctl text-[11px] font-semibold bg-bad-bg text-bad border border-bad-bd">
          Critical
        </span>
      );
    case "High":
      return (
        <span className="inline-flex items-center px-2 py-0.5 rounded-ctl text-[11px] font-semibold bg-warn-bg text-warn border border-warn-bd">
          High
        </span>
      );
    case "Medium":
      return (
        <span className="inline-flex items-center px-2 py-0.5 rounded-ctl text-[11px] font-semibold bg-info-bg text-info border border-info-bd">
          Medium
        </span>
      );
    case "Low":
      return (
        <span className="inline-flex items-center px-2 py-0.5 rounded-ctl text-[11px] font-semibold bg-good-bg text-good border border-good-bd">
          Low
        </span>
      );
    case "Unscored":
    default:
      return (
        <span className="inline-flex items-center px-2 py-0.5 rounded-ctl text-[11px] font-semibold bg-surface-2 text-muted border border-line">
          Unscored
        </span>
      );
  }
};
