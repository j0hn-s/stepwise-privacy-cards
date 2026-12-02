import React, { useState } from 'react';
import { useQuery, useMutation } from '@tanstack/react-query';
import { api } from '../lib/api.js';

/**
 * The Governance tab — a deliberately separate, demo-oriented view of the
 * Solid-specific machinery: real pod identity/resources, and SOLID-SCOPE-001
 * (roadmap item 6, "make the Solid governance gate real") made interactive —
 * pick a subject, try a hypothetical consent.scope, and see the gate's
 * verdict change live, without writing anything to disk or to the running
 * CSS instance. This is scaffolding for explaining the Solid integration to
 * reviewers; see App.jsx for how to remove it independently of the main
 * dashboard.
 */
export function GovernancePanel() {
  const { data: pods = [] } = useQuery({
    queryKey: ['pods', 'governance-list'],
    queryFn: () => api.listPods({ limit: 100 }),
  });
  const [subjectId, setSubjectId] = useState('');
  const activeSubject = subjectId || pods[0]?.subject_id || '';

  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <div className="panel">
        <h2 style={{ margin: '0 0 6px' }}>Solid governance</h2>
        <p style={{ fontSize: 12, color: 'var(--muted)', margin: 0 }}>
          Everything on this tab talks to a real, running Community Solid Server federation —
          not a mock. Each patient below is a real CSS account with its own WebID, a real
          Ed25519-signed consent receipt, and a real Web Access Control list. The panel on the
          right is the operational gate: it compares what a subject actually{' '}
          <em>consented to</em> (<code>consent.scope</code>, signed, on their pod) against what
          the declared card architecture needs to run, and excludes the subject on a mismatch —
          turning the signed receipt from a record of what happened into a constraint on what's
          allowed to happen.
        </p>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
        <PodExplorer pods={pods} subjectId={activeSubject} onSelect={setSubjectId} />
        <ScopeGate subjectId={activeSubject} />
      </div>
    </div>
  );
}

function PodExplorer({ pods, subjectId, onSelect }) {
  const { data: detail, isLoading } = useQuery({
    queryKey: ['pods', 'detail', subjectId],
    queryFn: () => api.podDetail(subjectId),
    enabled: !!subjectId,
  });

  return (
    <div className="panel">
      <h3 style={{ margin: '0 0 8px' }}>Pod explorer</h3>
      <label>Subject</label>
      <select value={subjectId} onChange={(e) => onSelect(e.target.value)}>
        {pods.map((p) => (
          <option key={p.subject_id} value={p.subject_id}>{p.subject_id}</option>
        ))}
      </select>

      {isLoading && <div style={{ marginTop: 8 }}>Loading…</div>}
      {detail && (
        <div style={{ fontSize: 12, marginTop: 10 }}>
          <Row label="WebID" value={<code style={{ fontSize: 11 }}>{detail.webid}</code>} />
          <Row label="CSS instance" value={`#${detail.instance_index}`} />
          <Row label="Signature" value={
            detail.consent_signature_valid_at_load
              ? <span style={{ color: 'var(--green)' }}>verifies ✓</span>
              : <span style={{ color: 'var(--red)' }}>fails ✗</span>
          } />
          <Row label="Granted scope" value={
            <ul style={{ margin: '2px 0', paddingLeft: 16 }}>
              {(detail.consent?.scope || []).map((s) => <li key={s}><code>{s}</code></li>)}
            </ul>
          } />
          <div style={{ marginTop: 8, paddingTop: 8, borderTop: '1px solid var(--border)' }}>
            <div style={{ color: 'var(--muted)', marginBottom: 4 }}>Live pod resources (click to fetch from the real server):</div>
            <ul style={{ margin: 0, paddingLeft: 16, fontSize: 11 }}>
              {Object.entries(detail.resource_urls || {}).length === 0 && (
                <li style={{ color: 'var(--muted)' }}>
                  Not yet provisioned on a live CSS instance — run{' '}
                  <code>populate.py</code> to see real URLs here.
                </li>
              )}
              {Object.entries(detail.resource_urls || {}).map(([name, url]) => (
                <li key={name}>
                  <a href={url} target="_blank" rel="noreferrer">{name}</a>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </div>
  );
}

function Row({ label, value }) {
  return (
    <div style={{ display: 'flex', gap: 8, margin: '4px 0', alignItems: 'baseline' }}>
      <div style={{ color: 'var(--muted)', minWidth: 110 }}>{label}</div>
      <div>{value}</div>
    </div>
  );
}

const KNOWN_SCOPES = ['read:imaging-slice', 'participation-log:append-only'];

function ScopeGate({ subjectId }) {
  const { data: req } = useQuery({
    queryKey: ['rules', 'scope-requirements'],
    queryFn: () => api.scopeRequirements(),
  });
  const { data: detail } = useQuery({
    queryKey: ['pods', 'detail', subjectId],
    queryFn: () => api.podDetail(subjectId),
    enabled: !!subjectId,
  });

  const [scope, setScope] = useState(new Set());
  const [loadedFor, setLoadedFor] = useState('');
  if (detail && loadedFor !== subjectId) {
    setScope(new Set(detail.consent?.scope || []));
    setLoadedFor(subjectId);
  }

  const preview = useMutation({
    mutationFn: () => api.scopePreview(subjectId, Array.from(scope)),
  });

  const toggle = (s) => {
    const next = new Set(scope);
    next.has(s) ? next.delete(s) : next.add(s);
    setScope(next);
    preview.reset();
  };

  return (
    <div className="panel">
      <h3 style={{ margin: '0 0 4px' }}>Governance gate — SOLID-SCOPE-001</h3>
      <p style={{ fontSize: 11, color: 'var(--muted)', margin: '0 0 8px' }}>
        This card declares <code>{(req?.declared_primitives || []).join(', ') || '—'}</code>,
        which requires the grant{req?.required_for_this_card?.length === 1 ? '' : 's'}{' '}
        {(req?.required_for_this_card || []).map((s) => <code key={s}> {s} </code>)}.
        Toggle <strong>{subjectId || '…'}</strong>'s hypothetical consent below and check
        whether the gate would let their pod participate — nothing is written anywhere.
      </p>

      <div style={{ margin: '8px 0' }}>
        {KNOWN_SCOPES.map((s) => (
          <label key={s} style={{ display: 'flex', alignItems: 'center', gap: 6, textTransform: 'none', fontWeight: 400, color: 'var(--fg)' }}>
            <input type="checkbox" checked={scope.has(s)} onChange={() => toggle(s)} style={{ width: 'auto' }} />
            <code style={{ fontSize: 12 }}>{s}</code>
            {req?.required_by_primitive && Object.entries(req.required_by_primitive)
              .filter(([, required]) => required === s)
              .map(([pid]) => (
                <span key={pid} style={{ fontSize: 10, color: 'var(--muted)' }}>(required by {pid})</span>
              ))}
          </label>
        ))}
      </div>

      <button className="primary" disabled={!subjectId || preview.isPending} onClick={() => preview.mutate()}>
        {preview.isPending ? 'Checking…' : 'Check governance gate'}
      </button>

      {preview.data && (
        <div style={{ marginTop: 12, paddingTop: 10, borderTop: '1px solid var(--border)' }}>
          <div style={{ fontSize: 14, fontWeight: 700, color: preview.data.included ? 'var(--green)' : 'var(--red)' }}>
            {preview.data.included ? '✓ Included' : '✗ Excluded'}
          </div>
          {preview.data.findings.length === 0 && (
            <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 4 }}>No findings.</div>
          )}
          <ul style={{ listStyle: 'none', paddingLeft: 0, marginTop: 6 }}>
            {preview.data.findings.map((f) => (
              <li key={f.rule_id} className={`severity-${f.severity}`} style={{ fontSize: 12, padding: '4px 0', borderBottom: '1px solid var(--border)' }}>
                <span className={`badge ${f.severity}`}>{f.severity}</span>{' '}
                <strong>{f.rule_id}</strong> — {f.name}
                <div style={{ color: 'var(--fg)', fontSize: 11, marginTop: 2 }}>{f.detail}</div>
              </li>
            ))}
          </ul>
        </div>
      )}
      {preview.error && (
        <div style={{ color: 'var(--red)', fontSize: 12, marginTop: 8 }}>{String(preview.error.message)}</div>
      )}
    </div>
  );
}
