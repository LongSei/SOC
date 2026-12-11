import React, { useEffect, useId, useRef, useState } from "react";
import { AuthRequiredError, fetchFeatureDeviation } from "../api";
import type { DeviationSide, FeatureDeviation, FeatureDeviationRow } from "../types";

// Biểu đồ "feature lệch so với phân vị train" (đề xuất v1.0.0-C). Mỗi hàng: dải p10-p90 của train,
// vạch p50 (khi xác định được) và giá trị của flow. Trục chung tính theo "độ rộng dải" trên thang
// asinh(x/s) (backend tính), nên so được giữa các feature khác đơn vị. Không phải đóng góp của model.

const W = 640;
const LABEL_W = 132;
const VALUE_W = 150;
const PLOT_X0 = LABEL_W;
const PLOT_X1 = W - VALUE_W;
const ROW_H = 34;
const TOP_PAD = 8;
const AXIS_H = 34;

const SIDE_TEXT: Record<DeviationSide, string> = {
  above_p90: "trên p90",
  below_p10: "dưới p10",
  within: "trong dải p10-p90",
};

export function formatValue(v: number | null): string {
  if (v === null || !Number.isFinite(v)) return "không có";
  if (v === 0) return "0";
  const abs = Math.abs(v);
  if (abs >= 1e6 || abs < 1e-3) return v.toExponential(2);
  if (abs >= 1000) return Math.round(v).toLocaleString("vi-VN");
  return Number(v.toPrecision(3)).toString();
}

function describeRow(r: FeatureDeviationRow): string {
  const band = r.degenerate_band ? `p10 = p90 = ${formatValue(r.p10)}` : `p10 ${formatValue(r.p10)}, p90 ${formatValue(r.p90)}`;
  const dev = r.side === "within" ? "" : `, lệch ${r.deviation.toFixed(2)} độ rộng dải`;
  return `${r.feature}: giá trị ${formatValue(r.value)}, ${SIDE_TEXT[r.side]} (${band}${dev})`;
}

interface Props {
  alertId: string;
  top?: number;
  /** Phiên hết hạn (401): App chuyển về màn đăng nhập như các view khác, không hiện lỗi inline. */
  onAuthRequired?: () => void;
}

export const FeatureDeviationChart: React.FC<Props> = ({ alertId, top = 5, onAuthRequired }) => {
  const [data, setData] = useState<FeatureDeviation | null>(null);
  const [error, setError] = useState<string | null>(null);
  const titleId = useId();
  const descId = useId();
  const authRequired = useRef(onAuthRequired);
  authRequired.current = onAuthRequired;

  useEffect(() => {
    let cancelled = false;
    setData(null);
    setError(null);
    fetchFeatureDeviation(alertId, top)
      .then((d) => !cancelled && setData(d))
      .catch((e: unknown) => {
        if (cancelled) return;
        if (e instanceof AuthRequiredError && authRequired.current) {
          authRequired.current();
          return;
        }
        setError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      cancelled = true;
    };
  }, [alertId, top]);

  if (error) {
    return (
      <p className="text-xs text-muted border border-line rounded-ctl p-3" data-testid="deviation-error">
        Không tải được biểu đồ độ lệch so với train: {error}
      </p>
    );
  }
  if (!data) {
    return <p className="text-xs text-muted p-3" data-testid="deviation-loading">Đang tải phân vị train...</p>;
  }

  const rows = data.top;
  const { u_min, u_max } = data.axis;
  const span = u_max - u_min || 1;
  const x = (u: number) => PLOT_X0 + ((Math.min(Math.max(u, u_min), u_max) - u_min) / span) * (PLOT_X1 - PLOT_X0);
  const plotH = rows.length * ROW_H;
  const H = TOP_PAD + plotH + AXIS_H;
  const gridTicks: number[] = [];
  for (let t = Math.ceil(u_min); t <= Math.floor(u_max); t++) gridTicks.push(t);
  const summaryText =
    rows.length === 0
      ? "Không có feature số nào của flow để so với phân vị train."
      : `${data.summary.outside_band}/${data.summary.evaluated} feature có dữ liệu nằm ngoài dải p10-p90 của train. ` +
        rows.map(describeRow).join("; ") + ".";

  return (
    <section aria-labelledby={titleId} className="space-y-2" data-testid="feature-deviation">
      <div className="flex items-baseline justify-between gap-2 flex-wrap">
        <h4 id={titleId} className="text-xs font-semibold text-muted uppercase tracking-wider">
          Feature lệch so với phân vị train
        </h4>
        <span className="text-[11px] text-muted" data-testid="deviation-count">
          {data.summary.outside_band}/{data.summary.evaluated} feature có dữ liệu nằm ngoài dải p10-p90
        </span>
      </div>

      {rows.length === 0 ? (
        <p className="text-xs text-muted border border-line rounded-ctl p-3">
          Flow không có feature số nào trong bảng phân vị train; không vẽ được biểu đồ.
        </p>
      ) : (
        <div className="rounded-ctl border border-line bg-surface p-2 overflow-x-auto">
          <svg
            viewBox={`0 0 ${W} ${H}`}
            width="100%"
            role="img"
            aria-labelledby={`${titleId} ${descId}`}
            className="min-w-[520px] text-ink"
            data-testid="deviation-svg"
          >
            <desc id={descId}>{summaryText}</desc>
            {/* lưới dọc mờ theo đơn vị độ rộng dải */}
            {gridTicks.map((t) => (
              <line key={`g${t}`} x1={x(t)} x2={x(t)} y1={TOP_PAD} y2={TOP_PAD + plotH}
                stroke="var(--grid, var(--border))" strokeWidth={1} strokeDasharray={t === 0 || t === 1 ? undefined : "2 3"} />
            ))}
            {rows.map((r, i) => {
              const cy = TOP_PAD + i * ROW_H + ROW_H / 2;
              const bandX0 = x(0);
              const bandX1 = x(r.u_p90);
              const vx = x(r.u_value);
              const outside = r.side !== "within";
              return (
                <g key={r.feature} data-testid={`deviation-row-${r.feature}`} data-side={r.side}>
                  <title>{describeRow(r)}</title>
                  <rect x={0} y={cy - ROW_H / 2} width={W} height={ROW_H} fill="transparent" />
                  <text x={LABEL_W - 8} y={cy + 4} textAnchor="end" fontSize={12} fontFamily="ui-monospace, monospace"
                    fontWeight={600} fill="currentColor">{r.feature}</text>
                  {/* dải p10-p90 của train; suy biến (p10 = p90) vẽ thành vạch đứng */}
                  {r.degenerate_band ? (
                    <rect x={bandX0 - 2} y={cy - 9} width={4} height={18} rx={2} fill="var(--accent)" opacity={0.45} />
                  ) : (
                    <rect x={bandX0} y={cy - 7} width={Math.max(bandX1 - bandX0, 2)} height={14} rx={4}
                      fill="var(--accent-soft)" stroke="var(--accent)" strokeOpacity={0.35} />
                  )}
                  {r.u_p50 !== null && (
                    <line x1={x(r.u_p50)} x2={x(r.u_p50)} y1={cy - 9} y2={cy + 9} stroke="var(--accent)" strokeWidth={2} />
                  )}
                  {/* đường nối từ mép dải tới giá trị khi nằm ngoài dải */}
                  {outside && (
                    <line x1={r.side === "above_p90" ? bandX1 : bandX0} x2={vx} y1={cy} y2={cy}
                      stroke="currentColor" strokeWidth={1.5} strokeDasharray="3 2" opacity={0.7} />
                  )}
                  {r.clipped ? (
                    <path
                      d={r.clipped === "high"
                        ? `M ${vx - 8} ${cy - 7} L ${vx + 2} ${cy} L ${vx - 8} ${cy + 7} Z`
                        : `M ${vx + 8} ${cy - 7} L ${vx - 2} ${cy} L ${vx + 8} ${cy + 7} Z`}
                      fill="currentColor"
                    />
                  ) : outside ? (
                    <rect x={vx - 5} y={cy - 5} width={10} height={10} transform={`rotate(45 ${vx} ${cy})`}
                      fill="currentColor" stroke="var(--surface)" strokeWidth={2} />
                  ) : (
                    <circle cx={vx} cy={cy} r={5} fill="var(--surface)" stroke="currentColor" strokeWidth={2} />
                  )}
                  <text x={PLOT_X1 + 10} y={cy - 2} fontSize={11} fontFamily="ui-monospace, monospace" fill="currentColor">
                    {formatValue(r.value)}
                    {r.clipped ? " (ngoài trục)" : ""}
                  </text>
                  <text x={PLOT_X1 + 10} y={cy + 11} fontSize={10} fill="var(--muted)">
                    {SIDE_TEXT[r.side]}
                    {outside ? ` · ${r.deviation.toFixed(2)}` : ""}
                  </text>
                </g>
              );
            })}
            {/* trục ngang */}
            <line x1={PLOT_X0} x2={PLOT_X1} y1={TOP_PAD + plotH} y2={TOP_PAD + plotH} stroke="var(--border-strong)" />
            {gridTicks.map((t) => (
              <text key={`t${t}`} x={x(t)} y={TOP_PAD + plotH + 13} textAnchor="middle" fontSize={10} fill="var(--muted)">
                {t === 0 ? "0 = p10" : t === 1 ? "1 = p90" : String(t)}
              </text>
            ))}
            <text x={(PLOT_X0 + PLOT_X1) / 2} y={TOP_PAD + plotH + 28} textAnchor="middle" fontSize={10} fill="var(--muted)">
              Vị trí theo số độ rộng dải p10-p90 của train (thang asinh)
            </text>
          </svg>
          <ul className="flex flex-wrap gap-x-4 gap-y-1 px-1 pt-1 text-[11px] text-muted" aria-label="Chú giải">
            <li className="flex items-center gap-1.5">
              <span aria-hidden="true" className="inline-block w-5 h-2.5 rounded-sm border border-accent bg-accent-soft" />
              Dải p10-p90 train
            </li>
            <li className="flex items-center gap-1.5">
              <span aria-hidden="true" className="inline-block w-0.5 h-3 bg-accent" />
              p50 train (không vẽ khi phân vị trùng mốc)
            </li>
            <li className="flex items-center gap-1.5">
              <span aria-hidden="true" className="inline-block w-2.5 h-2.5 rounded-full border-2 border-ink" />
              Flow, trong dải
            </li>
            <li className="flex items-center gap-1.5">
              <span aria-hidden="true" className="inline-block w-2 h-2 rotate-45 bg-ink" />
              Flow, ngoài dải (số bên phải: độ lệch)
            </li>
            <li className="flex items-center gap-1.5">
              <span aria-hidden="true" className="text-ink">▶</span>
              Vượt mép trục
            </li>
          </ul>
        </div>
      )}

      {(data.summary.missing.length > 0 || data.summary.invalid.length > 0) && (
        <div className="text-[11px] text-muted space-y-1" data-testid="deviation-missing">
          {data.summary.missing.length > 0 && (
            <details>
              <summary className="cursor-pointer">
                Không có dữ liệu: {data.summary.missing.length} feature (không vẽ, không coi là 0)
              </summary>
              <p className="font-mono pt-1 break-words">{data.summary.missing.join(", ")}</p>
            </details>
          )}
          {data.summary.invalid.length > 0 && (
            <p>
              Giá trị không hợp lệ (không vẽ): <span className="font-mono">{data.summary.invalid.join(", ")}</span>
            </p>
          )}
        </div>
      )}

      {rows.length > 0 && (
        <details className="text-[11px]">
          <summary className="cursor-pointer text-muted">Xem dạng bảng</summary>
          <table className="w-full mt-1 text-left font-mono" data-testid="deviation-table">
            <thead className="text-muted">
              <tr>
                <th className="py-1 pr-2">Feature</th>
                <th className="py-1 pr-2">Flow</th>
                <th className="py-1 pr-2">p10</th>
                <th className="py-1 pr-2">p50</th>
                <th className="py-1 pr-2">p90</th>
                <th className="py-1">Vị trí</th>
              </tr>
            </thead>
            <tbody className="text-ink">
              {rows.map((r) => (
                <tr key={r.feature}>
                  <td className="py-0.5 pr-2">{r.feature}</td>
                  <td className="py-0.5 pr-2">{formatValue(r.value)}</td>
                  <td className="py-0.5 pr-2">{formatValue(r.p10)}</td>
                  <td className="py-0.5 pr-2">{r.p50 === null ? "trùng mốc" : formatValue(r.p50)}</td>
                  <td className="py-0.5 pr-2">{formatValue(r.p90)}</td>
                  <td className="py-0.5">
                    {SIDE_TEXT[r.side]}
                    {r.side !== "within" ? ` (${r.deviation.toFixed(2)})` : ""}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}

      <p className="text-[11px] leading-relaxed text-muted" data-testid="deviation-note">
        Phân vị tính trên tập train
        {data.reference.train_rows ? ` (${data.reference.train_rows.toLocaleString("vi-VN")} flow)` : ""}, không dùng
        nhãn; đây không phải ngưỡng tấn công. Biểu đồ cho biết flow khác phân bố train ở đâu, không phải mức đóng góp
        của model vào score. Nằm trong dải không có nghĩa là an toàn. Độ lệch đo bằng số độ rộng dải p10-p90 trên thang
        asinh(x/s), với s là một phần mười mốc phân vị dương nhỏ nhất của feature, nên so được giữa các đơn vị khác nhau;
        dải hẹp hơn mức gấp đôi được nới tối thiểu nên p90 của dải đó có thể nằm trước mốc 1.
      </p>
    </section>
  );
};
