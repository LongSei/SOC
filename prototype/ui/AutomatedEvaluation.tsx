import React, { useEffect, useMemo, useState } from 'react';

interface Criteria {
  minRecall: number;
  minPrecision: number;
  minF2: number;
  maxFPR: number;
}

interface EvaluationProps {
  modelVersion?: string;
  datasetVersion?: string;
}

type EvaluationStatus = 'NOT_CONFIGURED' | 'EVALUATING' | 'PASS' | 'FAIL';

const confusionMatrix = { TP: 924, FP: 41, TN: 960, FN: 75 };
const totalSamples =
  confusionMatrix.TP + confusionMatrix.FP + confusionMatrix.TN + confusionMatrix.FN;

// Demo metrics are derived from the confusion matrix so the displayed values agree.
const mockMetrics = {
  precision: (confusionMatrix.TP / (confusionMatrix.TP + confusionMatrix.FP)) * 100,
  recall: (confusionMatrix.TP / (confusionMatrix.TP + confusionMatrix.FN)) * 100,
  f1:
    (2 * confusionMatrix.TP /
      (2 * confusionMatrix.TP + confusionMatrix.FP + confusionMatrix.FN)) *
    100,
  f2:
    (5 * confusionMatrix.TP /
      (5 * confusionMatrix.TP + 4 * confusionMatrix.FN + confusionMatrix.FP)) *
    100,
  fpr: (confusionMatrix.FP / (confusionMatrix.FP + confusionMatrix.TN)) * 100,
  accuracy:
    ((confusionMatrix.TP + confusionMatrix.TN) / totalSamples) * 100,
  // PR-AUC cannot be calculated from a single confusion matrix; this is a demo fixture.
  prauc: 93.85,
  totalSamples,
};

const formatPercent = (value: number) => `${value.toFixed(2)}%`;

const styles: Record<string, React.CSSProperties> = {
  card: {
    marginTop: 16,
    border: '1px solid #d6e0ee',
    borderRadius: 12,
    background: '#ffffff',
    overflow: 'hidden',
    color: '#24324a',
    boxShadow: '0 2px 6px rgba(34, 62, 104, 0.05)',
    fontFamily: 'inherit',
  },
  header: {
    minHeight: 48,
    padding: '10px 16px',
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 12,
    flexWrap: 'wrap',
    background: '#eaf1fb',
    borderBottom: '1px solid #d6e0ee',
  },
  headerTitle: {
    margin: 0,
    fontSize: 15,
    fontWeight: 700,
    color: '#1e2d48',
  },
  demoBadge: {
    display: 'inline-flex',
    alignItems: 'center',
    gap: 5,
    padding: '5px 9px',
    borderRadius: 999,
    background: '#fff4d6',
    border: '1px solid #f3d58c',
    color: '#925f00',
    fontSize: 11,
    fontWeight: 700,
    letterSpacing: '0.02em',
  },
  body: { padding: 16 },
  overview: {
    display: 'flex',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 16,
    flexWrap: 'wrap',
    paddingBottom: 13,
    marginBottom: 14,
    borderBottom: '1px solid #e6edf6',
  },
  metadata: {
    display: 'flex',
    flexWrap: 'wrap',
    gap: '6px 18px',
    fontSize: 12,
    lineHeight: 1.5,
    color: '#52627d',
  },
  metaItem: { whiteSpace: 'nowrap' },
  statusBlock: { minWidth: 125, textAlign: 'right' },
  statusLabel: {
    marginBottom: 5,
    color: '#72819a',
    fontSize: 11,
    fontWeight: 600,
  },
  statusPill: {
    display: 'inline-flex',
    alignItems: 'center',
    padding: '5px 10px',
    borderRadius: 999,
    fontSize: 11,
    fontWeight: 800,
    letterSpacing: '0.03em',
  },
  sectionTitle: {
    margin: '0 0 9px',
    color: '#273754',
    fontSize: 13,
    fontWeight: 700,
  },
  metricGrid: {
    display: 'grid',
    gridTemplateColumns: 'repeat(auto-fit, minmax(125px, 1fr))',
    gap: 8,
    marginBottom: 14,
  },
  metricCard: {
    minWidth: 0,
    padding: '10px 11px',
    border: '1px solid #dce6f3',
    borderRadius: 9,
    background: '#fbfdff',
  },
  metricLabel: {
    marginBottom: 5,
    color: '#66758f',
    fontSize: 11,
    fontWeight: 600,
  },
  metricValue: {
    color: '#1d4ed8',
    fontSize: 19,
    lineHeight: 1.2,
    fontWeight: 750,
    fontVariantNumeric: 'tabular-nums',
  },
  priorityTag: {
    display: 'inline-block',
    marginLeft: 5,
    padding: '2px 5px',
    borderRadius: 4,
    background: '#e9f0ff',
    color: '#2456d8',
    fontSize: 9,
    fontWeight: 700,
    verticalAlign: 'middle',
  },
  secondaryMetrics: {
    display: 'flex',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 7,
    marginTop: -4,
    marginBottom: 16,
  },
  secondaryChip: {
    padding: '5px 8px',
    borderRadius: 6,
    border: '1px solid #e1e8f2',
    background: '#f8fafd',
    color: '#566680',
    fontSize: 11,
  },
  lowerGrid: {
    display: 'grid',
    gridTemplateColumns: 'repeat(auto-fit, minmax(290px, 1fr))',
    gap: 16,
    alignItems: 'start',
  },
  tableWrap: {
    overflowX: 'auto',
    border: '1px solid #e1e8f2',
    borderRadius: 9,
  },
  table: {
    width: '100%',
    borderCollapse: 'collapse',
    fontSize: 11,
    whiteSpace: 'nowrap',
  },
  th: {
    padding: '8px 9px',
    background: '#f4f7fb',
    color: '#52627d',
    textAlign: 'left',
    fontWeight: 700,
    borderBottom: '1px solid #e1e8f2',
  },
  td: {
    padding: '7px 9px',
    color: '#34435c',
    borderBottom: '1px solid #edf1f6',
  },
  input: {
    width: 48,
    padding: '4px 5px',
    border: '1px solid #cbd8ea',
    borderRadius: 5,
    color: '#263650',
    background: '#fff',
    fontSize: 11,
    textAlign: 'right',
    outlineColor: '#2563eb',
  },
  matrixGrid: {
    display: 'grid',
    gridTemplateColumns: 'repeat(2, minmax(0, 1fr))',
    gap: 7,
  },
  matrixCell: {
    minWidth: 0,
    padding: '9px 8px',
    textAlign: 'center',
    border: '1px solid',
    borderRadius: 8,
  },
  matrixLabel: { fontSize: 10, fontWeight: 750, marginBottom: 4 },
  matrixValue: {
    fontSize: 19,
    lineHeight: 1.15,
    fontWeight: 750,
    fontVariantNumeric: 'tabular-nums',
  },
  matrixHint: { marginTop: 3, fontSize: 10, lineHeight: 1.35, color: '#65738a' },
  logBox: {
    marginTop: 14,
    padding: '9px 11px',
    minHeight: 42,
    border: '1px solid #dce6f3',
    borderRadius: 8,
    background: '#f7f9fc',
    color: '#53627b',
    fontFamily: 'Consolas, monospace',
    fontSize: 10,
    lineHeight: 1.55,
  },
  actions: {
    display: 'flex',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 8,
    marginTop: 11,
  },
  primaryButton: {
    display: 'inline-flex',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 7,
    padding: '8px 13px',
    border: '1px solid #2456df',
    borderRadius: 7,
    background: '#2456df',
    color: '#fff',
    fontSize: 12,
    fontWeight: 700,
    cursor: 'pointer',
  },
  secondaryButton: {
    display: 'inline-flex',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 7,
    padding: '8px 12px',
    border: '1px solid #cbd8ea',
    borderRadius: 7,
    background: '#fff',
    color: '#34435c',
    fontSize: 12,
    fontWeight: 650,
    cursor: 'pointer',
  },
  helper: { marginLeft: 'auto', color: '#8290a5', fontSize: 10 },
};

export const AutomatedEvaluation: React.FC<EvaluationProps> = ({
  modelVersion = 'v0.2.0_f2_optimized',
  datasetVersion = 'UNSW-NB15_v2',
}) => {
  const [status, setStatus] = useState<EvaluationStatus>('NOT_CONFIGURED');
  const [isEvaluating, setIsEvaluating] = useState(false);
  const [logSteps, setLogSteps] = useState<string[]>([]);
  const [criteria, setCriteria] = useState<Criteria>({
    minRecall: 90,
    minPrecision: 85,
    minF2: 90,
    maxFPR: 5,
  });

  const evaluation = useMemo(() => {
    const details = {
      recall: mockMetrics.recall >= criteria.minRecall,
      precision: mockMetrics.precision >= criteria.minPrecision,
      f2: mockMetrics.f2 >= criteria.minF2,
      fpr: mockMetrics.fpr <= criteria.maxFPR,
    };
    return {
      details,
      isPass: Object.values(details).every(Boolean),
    };
  }, [criteria]);

  useEffect(() => {
    if (status === 'PASS' || status === 'FAIL') {
      setStatus(evaluation.isPass ? 'PASS' : 'FAIL');
    }
  }, [criteria, evaluation.isPass, status]);

  const updateCriteria = (key: keyof Criteria, rawValue: string) => {
    const parsed = Number(rawValue);
    if (!Number.isFinite(parsed)) return;
    setCriteria((current) => ({ ...current, [key]: Math.min(100, Math.max(0, parsed)) }));
  };

  const handleRunEvaluation = () => {
    if (isEvaluating) return;
    setIsEvaluating(true);
    setStatus('EVALUATING');
    setLogSteps(['[1/4] Collecting ML predictions from Component B...']);

    window.setTimeout(
      () => setLogSteps((prev) => [...prev, '[2/4] Loading ground-truth labels (DEMO FIXTURE)...']),
      450,
    );
    window.setTimeout(
      () => setLogSteps((prev) => [...prev, '[3/4] Calculating metrics and confusion matrix...']),
      900,
    );
    window.setTimeout(
      () => setLogSteps((prev) => [...prev, '[4/4] Comparing metrics with configured criteria...']),
      1350,
    );
    window.setTimeout(() => {
      setStatus(evaluation.isPass ? 'PASS' : 'FAIL');
      setIsEvaluating(false);
    }, 1800);
  };

  const handleExportReport = () => {
    if (status === 'NOT_CONFIGURED' || status === 'EVALUATING') return;

    const reportData = {
      timestamp: new Date().toISOString(),
      evaluation_status: status,
      model_info: {
        model_name: 'HistGradientBoostingClassifier',
        model_version: modelVersion,
        dataset_version: datasetVersion,
        evaluation_split: 'validation',
        total_samples: mockMetrics.totalSamples,
      },
      criteria_configured: criteria,
      metrics_achieved: mockMetrics,
      confusion_matrix: confusionMatrix,
      criteria_verification: evaluation.details,
      conclusion: evaluation.isPass
        ? 'PASS - Model meets all configured evaluation criteria'
        : 'FAIL - Model does not meet all configured evaluation criteria',
      note: 'DEMO DATA / SIMULATED EVALUATION RESULTS',
    };

    const blob = new Blob([JSON.stringify(reportData, null, 2)], {
      type: 'application/json',
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `eval_report_${modelVersion}.json`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  };

  const statusStyle: React.CSSProperties =
    status === 'PASS'
      ? { background: '#e8f7ee', color: '#187345', border: '1px solid #b9e5ca' }
      : status === 'FAIL'
        ? { background: '#fff0ef', color: '#b42318', border: '1px solid #f5c5c1' }
        : status === 'EVALUATING'
          ? { background: '#eaf2ff', color: '#2456bd', border: '1px solid #cbdcfb' }
          : { background: '#f0f3f8', color: '#64748b', border: '1px solid #dce3ed' };

  const statusText = {
    NOT_CONFIGURED: 'NOT RUN YET',
    EVALUATING: 'EVALUATING...',
    PASS: '✓ PASS',
    FAIL: '✕ FAIL',
  }[status];

  const metricCards = [
    { label: 'Recall', value: mockMetrics.recall, priority: true },
    { label: 'F2-score', value: mockMetrics.f2, priority: true },
    { label: 'Precision', value: mockMetrics.precision },
    { label: 'FPR', value: mockMetrics.fpr },
  ];

  const criteriaRows: {
    key: keyof Criteria;
    label: string;
    actual: number;
    operator: string;
    priority?: boolean;
  }[] = [
    { key: 'minRecall', label: 'Recall', actual: mockMetrics.recall, operator: '≥', priority: true },
    { key: 'minF2', label: 'F2-score', actual: mockMetrics.f2, operator: '≥', priority: true },
    { key: 'minPrecision', label: 'Precision', actual: mockMetrics.precision, operator: '≥' },
    { key: 'maxFPR', label: 'FPR', actual: mockMetrics.fpr, operator: '≤' },
  ];

  return (
    <section style={styles.card} aria-label="Automated Model Evaluation">
      <header style={styles.header}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
          <h3 style={styles.headerTitle}>Automated Model Evaluation</h3>
        </div>
        <span style={styles.demoBadge}>⚠ DEMO DATA · SIMULATED</span>
      </header>

      <div style={styles.body}>
        <div style={styles.overview}>
          <div style={styles.metadata}>
            <span style={styles.metaItem}><strong>Model:</strong> HistGradientBoostingClassifier · {modelVersion}</span>
            <span style={styles.metaItem}><strong>Dataset:</strong> {datasetVersion}</span>
            <span style={styles.metaItem}><strong>Split:</strong> Validation · {mockMetrics.totalSamples.toLocaleString()} samples</span>
            <span style={styles.metaItem}><strong>Priority:</strong> Recall &amp; F2-score</span>
          </div>
          <div style={styles.statusBlock}>
            <div style={styles.statusLabel}>Evaluation status</div>
            <span style={{ ...styles.statusPill, ...statusStyle }}>{statusText}</span>
          </div>
        </div>

        <div style={styles.metricGrid}>
          {metricCards.map((metric) => (
            <div key={metric.label} style={styles.metricCard}>
              <div style={styles.metricLabel}>
                {metric.label}
                {metric.priority && <span style={styles.priorityTag}>PRIORITY</span>}
              </div>
              <div style={styles.metricValue}>{formatPercent(metric.value)}</div>
            </div>
          ))}
        </div>

        <div style={styles.secondaryMetrics}>
          <span style={styles.secondaryChip}>F1-score: <strong>{formatPercent(mockMetrics.f1)}</strong></span>
          <span style={styles.secondaryChip}>Accuracy: <strong>{formatPercent(mockMetrics.accuracy)}</strong></span>
          <span style={styles.secondaryChip}>PR-AUC: <strong>{formatPercent(mockMetrics.prauc)}</strong></span>
          <span style={styles.secondaryChip}>Samples: <strong>{mockMetrics.totalSamples.toLocaleString()}</strong></span>
        </div>

        <div style={styles.lowerGrid}>
          <div>
            <h4 style={styles.sectionTitle}>Evaluation criteria</h4>
            <div style={styles.tableWrap}>
              <table style={styles.table}>
                <thead>
                  <tr>
                    <th style={styles.th}>Metric</th>
                    <th style={styles.th}>Actual</th>
                    <th style={styles.th}>Required</th>
                    <th style={{ ...styles.th, textAlign: 'center' }}>Result</th>
                  </tr>
                </thead>
                <tbody>
                  {criteriaRows.map((row) => {
                    const passed =
                      row.operator === '≥'
                        ? row.actual >= criteria[row.key]
                        : row.actual <= criteria[row.key];
                    return (
                      <tr key={row.key}>
                        <td style={{ ...styles.td, fontWeight: row.priority ? 700 : 500 }}>
                          {row.label}{row.priority ? ' ★' : ''}
                        </td>
                        <td style={{ ...styles.td, fontWeight: 700, color: passed ? '#16804a' : '#c2413a' }}>
                          {formatPercent(row.actual)}
                        </td>
                        <td style={styles.td}>
                          {row.operator}{' '}
                          <input
                            aria-label={`${row.label} threshold`}
                            type="number"
                            min="0"
                            max="100"
                            step="0.5"
                            value={criteria[row.key]}
                            disabled={isEvaluating}
                            onChange={(event) => updateCriteria(row.key, event.target.value)}
                            style={styles.input}
                          />%
                        </td>
                        <td style={{ ...styles.td, textAlign: 'center', fontWeight: 800 }}>
                          {status === 'NOT_CONFIGURED' || status === 'EVALUATING'
                            ? <span style={{ color: '#94a3b8' }}>—</span>
                            : <span style={{ color: passed ? '#16804a' : '#c2413a' }}>{passed ? 'PASS' : 'FAIL'}</span>}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>

          <div>
            <h4 style={styles.sectionTitle}>Confusion matrix</h4>
            <div style={styles.matrixGrid}>
              <div style={{ ...styles.matrixCell, background: '#eef9f2', borderColor: '#c5e8d1' }}>
                <div style={{ ...styles.matrixLabel, color: '#187345' }}>TN · True Negative</div>
                <div style={styles.matrixValue}>{confusionMatrix.TN}</div>
                <div style={styles.matrixHint}>Benign nhận đúng</div>
              </div>
              <div style={{ ...styles.matrixCell, background: '#fff1f0', borderColor: '#f2cdca' }}>
                <div style={{ ...styles.matrixLabel, color: '#b42318' }}>FP · False Positive</div>
                <div style={styles.matrixValue}>{confusionMatrix.FP}</div>
                <div style={styles.matrixHint}>Cảnh báo nhầm</div>
              </div>
              <div style={{ ...styles.matrixCell, background: '#fff8e8', borderColor: '#f2dfad' }}>
                <div style={{ ...styles.matrixLabel, color: '#946200' }}>FN · False Negative</div>
                <div style={styles.matrixValue}>{confusionMatrix.FN}</div>
                <div style={styles.matrixHint}>Bỏ sót tấn công</div>
              </div>
              <div style={{ ...styles.matrixCell, background: '#eef9f2', borderColor: '#c5e8d1' }}>
                <div style={{ ...styles.matrixLabel, color: '#187345' }}>TP · True Positive</div>
                <div style={styles.matrixValue}>{confusionMatrix.TP}</div>
                <div style={styles.matrixHint}>Phát hiện đúng</div>
              </div>
            </div>
          </div>
        </div>

        <div style={styles.logBox} aria-live="polite">
          {logSteps.length === 0 && <span style={{ color: '#8290a5' }}>Ready to run automated evaluation.</span>}
          {logSteps.map((step, index) => <div key={`${step}-${index}`}>{step}</div>)}
          {status === 'PASS' && <strong style={{ color: '#16804a' }}>[RESULT] PASS — All configured criteria are met.</strong>}
          {status === 'FAIL' && <strong style={{ color: '#c2413a' }}>[RESULT] FAIL — One or more criteria are not met.</strong>}
        </div>

        <div style={styles.actions}>
          <button type="button" onClick={handleRunEvaluation} disabled={isEvaluating} style={{ ...styles.primaryButton, opacity: isEvaluating ? 0.65 : 1 }}>
            {isEvaluating ? '◌ Evaluating...' : '▶ Run Evaluation'}
          </button>
          <button
            type="button"
            onClick={handleExportReport}
            disabled={status === 'NOT_CONFIGURED' || status === 'EVALUATING'}
            style={{
              ...styles.secondaryButton,
              opacity: status === 'NOT_CONFIGURED' || status === 'EVALUATING' ? 0.5 : 1,
              cursor: status === 'NOT_CONFIGURED' || status === 'EVALUATING' ? 'not-allowed' : 'pointer',
            }}
          >
            ↓ Export JSON
          </button>
          <span style={styles.helper}>Threshold có thể chỉnh sửa trước khi chạy</span>
        </div>
      </div>
    </section>
  );
};

export default AutomatedEvaluation;
