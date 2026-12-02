import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '../lib/api.js';

/**
 * Cross-silo topology, shown top-down. By default the user sees one summary card
 * per CSS instance (a hospital/trust = one FL client); the per-patient pod list is
 * a click away, so the default view answers "how is the federation shaped" without
 * drowning the reviewer in hundreds of persona rows. See DASHBOARD_DESIGN §3.
 */
export function InstanceColumns({ nInstances }) {
  const columns = Array.from({ length: nInstances }, (_, i) => i);

  return (
    <div>
      <h3 style={{ margin: '0 0 4px' }}>Cross-silo federation ({nInstances} CSS instances)</h3>
      <p style={{ fontSize: 12, color: 'var(--muted)', margin: '0 0 10px' }}>
        Each <strong>CSS instance</strong> is one hospital/trust — a single federated-learning
        client that pools its patients' data locally and only shares model updates. Each
        <strong> pod</strong> is one patient's Solid data store, carrying their consent receipt
        and participation log. A pod's colour is the rule engine's per-subject verdict:{' '}
        <span style={{ color: 'var(--green)' }}>green</span> = included &amp; authorised,{' '}
        <span style={{ color: 'var(--amber)' }}>amber</span> = consent signature unverified,{' '}
        <span style={{ color: 'var(--red)' }}>red</span> = excluded (withdrawn / expired / mismatch).
        Click an instance to inspect its pods.
      </p>
      <div style={{ display: 'grid', gridTemplateColumns: `repeat(${Math.min(nInstances, 5)}, 1fr)`, gap: 8 }}>
        {columns.map((i) => <InstanceCard key={i} instanceIndex={i} />)}
      </div>
    </div>
  );
}

function InstanceCard({ instanceIndex }) {
  const { data: pods = [], isLoading, error } = useQuery({
    queryKey: ['pods', 'instance', instanceIndex],
    queryFn: () => api.listPods({ instanceIndex, limit: 500 }),
  });

  if (isLoading) return <div className="panel">Loading CSS-{instanceIndex}…</div>;
  if (error) return <div className="panel" style={{ color: 'var(--red)' }}>{String(error.message)}</div>;

  const positive = pods.filter((p) => p.expected_inclusion).length;
  const negative = pods.length - positive;
  const bad_sigs = pods.filter((p) => !p.consent_jws_valid).length;

  return (
    <div className="panel" style={{ padding: 10 }}>
      <strong>CSS-{instanceIndex}</strong>
      <div style={{ fontSize: 20, fontWeight: 700, margin: '4px 0' }}>{pods.length}</div>
      <div style={{ fontSize: 11, color: 'var(--muted)' }}>patients (pods)</div>
      {/* compact bar: included vs excluded */}
      <div style={{ display: 'flex', height: 8, borderRadius: 8, overflow: 'hidden', margin: '8px 0' }}>
        <div style={{ flex: positive, background: 'var(--green)' }} title={`${positive} included`} />
        <div style={{ flex: Math.max(negative, 0.001), background: 'var(--red)' }} title={`${negative} excluded`} />
      </div>
      <div style={{ fontSize: 11, color: 'var(--muted)' }}>
        {positive} included · {negative} excluded{bad_sigs ? ` · ${bad_sigs} bad-sig` : ''}
      </div>

      <details style={{ marginTop: 8 }}>
        <summary style={{ cursor: 'pointer', fontSize: 11, color: 'var(--accent)' }}>
          Inspect {pods.length} pods
        </summary>
        <ul style={{ listStyle: 'none', paddingLeft: 0, fontSize: 11, marginTop: 6, maxHeight: 260, overflow: 'auto' }}>
          {pods.map((p) => <PodRow key={p.subject_id} pod={p} />)}
        </ul>
      </details>
    </div>
  );
}

function PodRow({ pod }) {
  const sigOk = pod.consent_jws_valid;
  const expected = pod.expected_inclusion;
  const colour = expected ? 'var(--green)' : (sigOk ? 'var(--amber)' : 'var(--red)');
  return (
    <li style={{ color: colour, fontFamily: 'monospace' }}>
      {pod.subject_id}{pod.pod_index >= 0 ? ` [#${pod.pod_index}]` : ''}
      {!sigOk && ' ✗sig'}
    </li>
  );
}
