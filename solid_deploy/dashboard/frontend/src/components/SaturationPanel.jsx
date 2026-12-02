import React from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  ResponsiveContainer, LineChart, Line, XAxis, YAxis,
  Tooltip, Legend, CartesianGrid, ErrorBar,
} from 'recharts';
import { api } from '../lib/api.js';

/**
 * The load-bearing visual decision of the dashboard.
 *
 * Renders TWO lines on the same axis:
 *   • user-level epsilon bound (downward-trending — composition
 *     amplifies with more clients)
 *   • per-record TPR @ FPR=10⁻³ (often flat or non-monotonic)
 *
 * It MUST NOT collapse these into a single curve, and it MUST surface
 * the warning text that the backend ships with the data. See
 * docs/specifications/DASHBOARD_DESIGN.md §4.
 */
export function SaturationPanel() {
  const { data, isLoading, error } = useQuery({
    queryKey: ['saturation'],
    queryFn: () => api.getSaturation(),
  });

  if (isLoading) return <div>Loading saturation curve…</div>;
  if (error) return <div style={{ color: 'var(--red)' }}>{String(error.message)}</div>;

  const rows = data.points.map((p) => ({
    instance_count: p.instance_count,
    user_level: p.user_level_epsilon_bound,
    per_record: p.per_record_tpr_estimate,
    ci_low: p.per_record_tpr_ci_lower,
    ci_high: p.per_record_tpr_ci_upper,
    note: p.note,
  }));

  return (
    <div>
      <h3 style={{ margin: '0 0 12px' }}>Saturation: instance count vs privacy</h3>
      <div className="warning">{data.warning}</div>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
        <div style={{ height: 240 }}>
          <ResponsiveContainer>
            <LineChart data={rows} margin={{ top: 8, right: 16, bottom: 28, left: 12 }}>
              <CartesianGrid strokeDasharray="3 3" />
              <XAxis dataKey="instance_count" type="number" allowDecimals={false}
                     domain={['dataMin', 'dataMax']}
                     label={{ value: 'number of CSS instances (silos)', position: 'insideBottom', offset: -14 }} />
              <YAxis label={{ value: 'user-level ε bound', angle: -90, position: 'insideLeft', style: { textAnchor: 'middle' } }} />
              <Tooltip />
              <Legend verticalAlign="top" height={24} />
              <Line type="monotone" dataKey="user_level" name="user-level ε bound (amplifies with silos)"
                    stroke="var(--accent)" strokeWidth={2} />
            </LineChart>
          </ResponsiveContainer>
        </div>
        <div style={{ height: 240 }}>
          <ResponsiveContainer>
            <LineChart data={rows} margin={{ top: 8, right: 16, bottom: 28, left: 12 }}>
              <CartesianGrid strokeDasharray="3 3" />
              <XAxis dataKey="instance_count" type="number" allowDecimals={false}
                     domain={['dataMin', 'dataMax']}
                     label={{ value: 'number of CSS instances (silos)', position: 'insideBottom', offset: -14 }} />
              <YAxis label={{ value: 'worst-record TPR @ FPR=10⁻³', angle: -90, position: 'insideLeft', style: { textAnchor: 'middle' } }} />
              <Tooltip />
              <Legend verticalAlign="top" height={24} />
              <Line type="monotone" dataKey="per_record" name="empirical worst-record TPR (often flat / non-monotonic)"
                    stroke="var(--red)" strokeWidth={2}>
                <ErrorBar dataKey={(row) => row.per_record - row.ci_low} direction="y" />
              </Line>
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>
      <p style={{ fontSize: 11, color: 'var(--muted)', margin: '6px 0 0' }}>
        The point of putting these side by side: the ε bound (left) rises with more silos, yet the
        empirical worst-record attack rate (right) does not track it — the divergence ε cannot express.
      </p>
      <details style={{ marginTop: 8 }}>
        <summary style={{ cursor: 'pointer', color: 'var(--muted)', fontSize: 12 }}>
          Literature anchors
        </summary>
        <ul style={{ fontSize: 11, color: 'var(--muted)' }}>
          {data.literature_anchors.map((a) => <li key={a}>{a}</li>)}
        </ul>
      </details>
    </div>
  );
}
