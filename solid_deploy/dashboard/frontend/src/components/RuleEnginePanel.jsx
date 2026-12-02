import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '../lib/api.js';

const SEV_RANK = { RED: 0, AMBER: 1, GREEN: 2, INFO: 3 };

/**
 * The rule engine is a load-bearing part of the method: it is how the card's
 * declared metadata + the measured attack rates are turned into a risk verdict.
 * A reviewer will (rightly) ask *how* risk was assigned — so this panel pairs the
 * live findings with the catalogue (/api/rules/catalog) that explains each rule's
 * predicate, method, severity rationale, and mitigation. Default view stays light
 * (summary + finding titles); detail is one click away via <details>, so the
 * engine is interrogable without overload.
 */
export function RuleEnginePanel() {
  const { data, isLoading, error } = useQuery({
    queryKey: ['rules', 'evaluate-card'],
    queryFn: () => api.evaluateCard(),
  });
  const { data: catalog } = useQuery({
    queryKey: ['rules', 'catalog'],
    queryFn: () => api.ruleCatalog(),
  });

  if (isLoading) return <div>Evaluating card…</div>;
  if (error) return <div style={{ color: 'var(--red)' }}>{String(error.message)}</div>;

  const findings = [...(data.findings || [])].sort(
    (a, b) => (SEV_RANK[a.severity] ?? 9) - (SEV_RANK[b.severity] ?? 9),
  );
  const rules = catalog?.rules || {};
  const families = catalog?.families || {};

  return (
    <div>
      <h3 style={{ margin: '0 0 4px' }}>
        Rule engine{' '}
        <span className={`badge ${data.top_severity}`}>{data.top_severity}</span>
      </h3>

      {/* How risk is assigned — collapsed by default so it doesn't overload. */}
      <details style={{ marginBottom: 10 }}>
        <summary style={{ cursor: 'pointer', fontSize: 12, color: 'var(--muted)' }}>
          How does the rule engine assign risk?
        </summary>
        <div style={{ fontSize: 12, color: 'var(--fg)', marginTop: 6 }}>
          <p style={{ margin: '4px 0' }}>{catalog?.engine_note}</p>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 8, margin: '8px 0' }}>
            {Object.entries(families).map(([key, fam]) => (
              <div key={key} className="panel" style={{ padding: 8 }}>
                <strong>{key}-* · {fam.name}</strong>
                <div style={{ fontSize: 11, color: 'var(--muted)', marginTop: 4 }}>{fam.summary}</div>
                <div style={{ fontSize: 11, color: 'var(--muted)', marginTop: 4 }}><em>Method:</em> {fam.method}</div>
              </div>
            ))}
          </div>
          <ul style={{ fontSize: 11, color: 'var(--muted)', margin: 0, paddingLeft: 16 }}>
            {Object.entries(catalog?.severity_legend || {}).map(([s, txt]) => (
              <li key={s}><span className={`badge ${s}`}>{s}</span> {txt}</li>
            ))}
          </ul>
        </div>
      </details>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 8, marginBottom: 12 }}>
        {['RED', 'AMBER', 'GREEN', 'INFO'].map((s) => (
          <div key={s} className="panel" style={{ padding: 8, textAlign: 'center' }}>
            <div className={`severity-${s}`} style={{ fontSize: 24, fontWeight: 700 }}>
              {data.summary?.[s] ?? 0}
            </div>
            <div className={`severity-${s}`} style={{ fontSize: 11 }}>{s}</div>
          </div>
        ))}
      </div>

      <ul style={{ listStyle: 'none', paddingLeft: 0, margin: 0 }}>
        {findings.map((f) => {
          const cat = rules[f.rule_id] || {};
          return (
            <li key={f.rule_id} className={`severity-${f.severity}`}
                style={{ padding: '6px 0', borderBottom: '1px solid var(--border)' }}>
              <details>
                <summary style={{ cursor: 'pointer', listStyle: 'revert' }}>
                  <strong>{f.rule_id}</strong> <span className={`badge ${f.severity}`}>{f.severity}</span>{' '}
                  <span style={{ fontSize: 12, color: 'var(--fg)' }}>{f.name || cat.title}</span>
                </summary>
                <div style={{ fontSize: 11, color: 'var(--muted)', margin: '6px 0 6px 4px' }}>
                  <div style={{ color: 'var(--fg)', marginBottom: 4 }}>{f.detail}</div>
                  {cat.checks && <div><em>Checks:</em> {cat.checks}</div>}
                  {cat.method && <div><em>Method:</em> {cat.method}</div>}
                  {cat.why_red && <div><em>Why {f.severity}:</em> {cat.why_red}</div>}
                  {cat.mitigation && <div><em>Mitigation:</em> {cat.mitigation}</div>}
                  {(cat.references || f.references || []).length > 0 && (
                    <div><em>Refs:</em> {(cat.references || f.references).join('; ')}</div>
                  )}
                </div>
              </details>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
