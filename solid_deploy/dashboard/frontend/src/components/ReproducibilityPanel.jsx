import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '../lib/api.js';

/**
 * Makes the dashboard a reproducibility *surface*, not just a results viewer. It
 * (a) explains the three reproduction tiers and the dashboard's true role, and
 * (b) lists the committed, audit-trailed result records — the reproducible
 * artefacts — each with the config hash a re-run must reproduce. The deterministic
 * harness means a reproduction is verified by matching hashes, not eyeballing.
 */
export function ReproducibilityPanel() {
  const { data, isLoading, error } = useQuery({
    queryKey: ['results-index'],
    queryFn: () => api.listResults(),
  });

  return (
    <div>
      <h3 style={{ margin: '0 0 8px' }}>Reproducibility &amp; provenance</h3>

      <details open style={{ marginBottom: 10 }}>
        <summary style={{ cursor: 'pointer', fontSize: 12, color: 'var(--muted)' }}>
          What is reproducible, and what does this dashboard actually do?
        </summary>
        <div style={{ fontSize: 12, color: 'var(--fg)', marginTop: 6, lineHeight: 1.5 }}>
          <p style={{ margin: '4px 0' }}>
            Every number in the paper comes from one deterministic harness, addressed by a{' '}
            <strong>config hash</strong>; two runs at the same config produce the same hash and the
            same result. The dashboard is the <strong>interactive face</strong> of that harness: you
            can run the FL <em>mechanism</em> live (left/centre), inspect how risk is assigned
            (rule engine), and verify that a config you dial in matches a committed record below.
            The expensive empirical <em>attacks</em> (shadow-pool MIA) are precomputed — shown here
            and in the saturation/reconstruction panels — because a single number needs hours of
            compute. So: <strong>live for the mechanism, precomputed for the attacks</strong>, one
            harness behind both.
          </p>
          <p style={{ margin: '8px 0 4px' }}><strong>Three ways to reproduce:</strong></p>
          <ul style={{ margin: 0, paddingLeft: 16, fontSize: 12, color: 'var(--muted)' }}>
            <li><strong>Local, tutorial scale</strong> — <code>make integration</code> / a dashboard
              round: seconds, confirms the substrate + determinism on any machine.</li>
            <li><strong>Local, paper scale</strong> — <code>make eval-paper</code>: faithful but
              CPU-bound (hours/seed), for those with the patience or the cores.</li>
            <li><strong>Cloud, paper scale</strong> — a turnkey AWS run (small cost, a few hours):
              the practical route to the full results without a powerful local box.</li>
          </ul>
          {data?.note && <p style={{ margin: '8px 0 0', fontSize: 11, color: 'var(--muted)' }}>{data.note}</p>}
        </div>
      </details>

      {isLoading && <div>Indexing committed records…</div>}
      {error && <div style={{ color: 'var(--red)' }}>{String(error.message)}</div>}
      {data && (
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
          <thead>
            <tr style={{ textAlign: 'left', color: 'var(--muted)' }}>
              <th style={{ padding: '4px 6px' }}>SQ</th>
              <th style={{ padding: '4px 6px' }}>headline</th>
              <th style={{ padding: '4px 6px' }}>config hash</th>
              <th style={{ padding: '4px 6px' }}>recorded</th>
            </tr>
          </thead>
          <tbody>
            {data.records.map((r) => (
              <tr key={r.variant} style={{ borderTop: '1px solid var(--border)' }}>
                <td style={{ padding: '4px 6px', fontWeight: 600 }}>{r.variant}</td>
                <td style={{ padding: '4px 6px' }}>
                  {r.headline_metric
                    ? <span><span style={{ color: 'var(--muted)' }}>{r.headline_metric}</span>{' = '}
                        <strong>{typeof r.headline_value === 'number' ? r.headline_value.toFixed(4) : String(r.headline_value)}</strong></span>
                    : <span style={{ color: 'var(--muted)' }}>—</span>}
                </td>
                <td style={{ padding: '4px 6px', fontFamily: 'monospace' }}>
                  {r.config_hash ? r.config_hash.slice(0, 12) : '—'}
                </td>
                <td style={{ padding: '4px 6px', color: 'var(--muted)' }}>
                  {(r.timestamp_utc || '').slice(0, 10)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
