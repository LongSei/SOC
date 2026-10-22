import React from "react";
import type { PriorityLevel } from "../types";

export const PriorityBadge: React.FC<{ priority: PriorityLevel }> = ({ priority }) => {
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
