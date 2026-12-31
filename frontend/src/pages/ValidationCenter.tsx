import React, { useEffect, useState } from 'react';
import { api } from '../services/api';
import { Language } from '../i18n/translations';

interface Props { lang: Language }
interface Result {
  schema_version: number;
  benchmark_label: string;
  reference_count: number;
  observed_count: number;
  missing_count: number;
  matched_count: number;
  withheld_count: number;
  coverage: number | null;
  exact_match_rate: number | null;
  prediction_labels: string[];
  confusion_matrix: { true_label: string; preds: number[] }[];
  errors: { case_id: string; ground_truth: string; model_prediction: string; type: string; confidence: number | null; epistemic_uncertainty: number | null }[];
}
const percent = (x: number | null) => typeof x === 'number' && Number.isFinite(x) ? (x * 100).toFixed(1) + '%' : '—';

export const ValidationCenter: React.FC<Props> = () => {
  const [metrics, setMetrics] = useState<Result | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError('');
    api.getValidationMetrics().then((m: Result) => {
      if (m?.schema_version !== 2 || !Array.isArray(m.confusion_matrix) ||
          !Array.isArray(m.prediction_labels) || !Array.isArray(m.errors)) {
        throw new Error('The current backend has not supplied a verified synthetic evaluation report.');
      }
      if (!cancelled) setMetrics(m);
    }).catch((err: unknown) => {
      if (!cancelled) {
        setMetrics(null);
        setError(err instanceof Error ? err.message : 'Unable to load evaluation.');
      }
    }).finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [attempt]);

  if (loading) return <div className="card" style={{ padding: 40 }}>Loading synthetic evaluation…</div>;
  if (error || !metrics) return (
    <section className="card" role="alert">
      <h2>Evaluation unavailable</h2>
      <p>{error || 'No evaluation report is available.'}</p>
      <button className="btn btn-primary" onClick={() => setAttempt(a => a + 1)}>Retry</button>
    </section>
  );

  const cards = [
    { title: 'Reference images', value: metrics.reference_count, detail: 'Generated cases A–E, two eyes each' },
    { title: 'Results available', value: metrics.observed_count, detail: metrics.missing_count + ' missing' },
    { title: 'Exact reference matches', value: percent(metrics.exact_match_rate), detail: metrics.matched_count + ' matches; withheld results count as non-matches' },
    { title: 'Assessment coverage', value: percent(metrics.coverage), detail: metrics.withheld_count + ' withheld results' },
  ];
  return (
    <div>
      <div style={{ marginBottom: 24 }}>
        <h2 style={{ fontSize: 28, margin: 0 }}>Research Validation & Performance Center</h2>
        <p style={{ color: 'var(--text-muted)' }}>{metrics.benchmark_label}</p>
      </div>
      <section className="card" style={{ marginBottom: 20, borderLeft: '4px solid var(--brand-amber)' }}>
        <strong>Clinical validation: not performed</strong>
        <p>These are measured comparisons of stored prototype predictions with generated severity references. They are not evidence of diagnostic accuracy. Clinical sensitivity, specificity, AUROC, and calibration are unavailable until a trained model is evaluated on an independent labelled dataset.</p>
      </section>
      <div className="grid-4" style={{ marginBottom: 24 }}>
        {cards.map(card => <div className="card" key={card.title}>
          <div style={{ color: 'var(--text-muted)', fontSize: 12, fontWeight: 700 }}>{card.title}</div>
          <div style={{ fontSize: 30, fontWeight: 800, color: 'var(--brand-cyan)' }}>{card.value}</div>
          <div style={{ color: 'var(--text-muted)', fontSize: 12 }}>{card.detail}</div>
        </div>)}
      </div>
      <section className="card" style={{ marginBottom: 24 }}>
        <h3>Synthetic severity confusion matrix</h3>
        <p style={{ color: 'var(--text-muted)' }}>Rows: generated reference • Columns: stored prediction • U: unable to assess</p>
        <div style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', textAlign: 'center', borderCollapse: 'collapse' }}>
            <thead><tr><th>Reference / prediction</th>{metrics.prediction_labels.map(label => <th key={label}>{label}</th>)}</tr></thead>
            <tbody>{metrics.confusion_matrix.map((row, i) => <tr key={row.true_label}>
              <th style={{ padding: 12 }}>{row.true_label}</th>
              {row.preds.map((value, j) => <td key={j} style={{ padding: 12, background: value > 0 && i === j ? 'var(--bg-secondary)' : undefined, fontWeight: value ? 700 : 400 }}>{value}</td>)}
            </tr>)}</tbody>
          </table>
        </div>
      </section>
      <section className="card">
        <h3>Observed discrepancies and abstentions</h3>
        <p style={{ color: 'var(--text-muted)' }}>Only results from the generated reference set are shown. Causes have not been clinically adjudicated.</p>
        {metrics.errors.length === 0 ? <p>No discrepancies among available results.</p> : (
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%' }}>
              <thead><tr><th>Image</th><th>Reference</th><th>Prediction</th><th>Observation</th><th>Prototype confidence</th></tr></thead>
              <tbody>{metrics.errors.map(e => <tr key={e.case_id}><td>{e.case_id}</td><td>{e.ground_truth}</td><td>{e.model_prediction}</td><td>{e.type}</td><td>{percent(e.confidence)}</td></tr>)}</tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
};
