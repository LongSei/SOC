import React from "react";
import { X, Network, Server } from "lucide-react";
import type { Alert } from "../types";
import { FeatureDeviationChart } from "./FeatureDeviationChart";
import { SCORE_HINT } from "./policyDisplay";

interface FlowDetailsModalProps {
  alert: Alert | null;
  onClose: () => void;
  /** Gọi khi API trả 401 (phiên hết hạn) để App về màn đăng nhập. */
  onAuthRequired?: () => void;
}

export const FlowDetailsModal: React.FC<FlowDetailsModalProps> = ({ alert, onClose, onAuthRequired }) => {
  if (!alert) return null;

  const features = alert.flow_features || {};

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/40 backdrop-blur-sm">
      <div className="rounded-card border border-line bg-structure p-[3px] shadow-pop w-full max-w-2xl max-h-[85vh] flex flex-col overflow-hidden animate-in fade-in zoom-in-95 duration-150">
        <div className="rounded-inner border border-line bg-surface flex flex-col max-h-[calc(85vh-6px)] overflow-hidden">
          <div className="flex items-center justify-between px-5 py-3.5 border-b border-line bg-structure text-structure-ink">
            <div className="flex items-center gap-2">
              <Network className="w-5 h-5 text-accent" />
              <h3 className="text-sm font-bold text-ink">Chi Tiết Network Flow: {alert.event_id}</h3>
            </div>
            <button
              onClick={onClose}
              className="p-1 rounded-ctl text-muted hover:text-ink hover:bg-structure-2 transition"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          <div className="p-5 overflow-y-auto space-y-4">
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 bg-page p-3.5 rounded-ctl border border-line text-xs font-mono">
              <div>
                <span className="text-muted block text-[10px] uppercase font-semibold">Alert ID</span>
                <span className="text-accent font-bold">{alert.alert_id}</span>
              </div>
              <div>
                <span className="text-muted block text-[10px] uppercase font-semibold">Run ID</span>
                <span className="text-ink">{alert.run_id}</span>
              </div>
              <div>
                <span className="text-muted block text-[10px] uppercase font-semibold" title={SCORE_HINT}>ML Score</span>
                <span className="text-ink font-bold" title={SCORE_HINT}>{alert.score !== null ? alert.score.toFixed(4) : "N/A"}</span>
              </div>
              <div>
                <span className="text-muted block text-[10px] uppercase font-semibold">Trạng Thái</span>
                <span className="text-good font-bold uppercase">{alert.case_status}</span>
              </div>
            </div>

            <FeatureDeviationChart alertId={alert.alert_id} onAuthRequired={onAuthRequired} />

            <h4 className="text-xs font-semibold text-muted uppercase tracking-wider flex items-center gap-1.5">
              <Server className="w-3.5 h-3.5 text-accent" />
              Đặc trưng Flow UNSW-NB15
            </h4>

            <div className="rounded-ctl border border-line overflow-hidden bg-surface">
              <table className="w-full text-xs text-left">
                <thead className="bg-structure text-structure-ink border-b border-line uppercase text-[10px] font-semibold">
                  <tr>
                    <th className="py-2 px-3">Tên Trường (Feature)</th>
                    <th className="py-2 px-3">Giá Trị</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line font-mono text-ink text-xs">
                  {Object.entries(features).map(([key, val]) => (
                    <tr key={key} className="hover:bg-page transition">
                      <td className="py-2 px-3 font-semibold text-accent">{key}</td>
                      <td className="py-2 px-3">{String(val)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="px-5 py-3 border-t border-line bg-structure flex justify-end">
            <button
              onClick={onClose}
              className="rounded-ctl border border-line bg-surface px-4 py-1.5 text-xs font-semibold text-ink hover:bg-page transition shadow-sm"
            >
              Đóng
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
