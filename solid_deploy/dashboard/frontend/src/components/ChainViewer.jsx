import React from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../lib/api.js';

export function ChainViewer() {
  const qc = useQueryClient();
  const { data: blocks = [], isLoading } = useQuery({
    queryKey: ['chain'],
    queryFn: () => api.listChainBlocks(),
  });
  const verify = useMutation({
    mutationFn: () => api.verifyChain(),
    onSettled: () => qc.invalidateQueries({ queryKey: ['chain'] }),
  });

  return (
    <div>
      <h3 style={{ margin: '0 0 6px' }}>Coordinator hash chain</h3>
      <details style={{ marginBottom: 8 }}>
        <summary style={{ cursor: 'pointer', fontSize: 12, color: 'var(--muted)' }}>
          What is this, and what can it prove?
        </summary>
        <div style={{ fontSize: 12, color: 'var(--fg)', marginTop: 6 }}>
          An append-only log: each round commits the aggregated model's hash + the participating
          silos, linked to the previous block (<code>prev</code> = prior block's hash), all signed
          by the coordinator. Tampering with any block breaks the chain — "Verify chain" checks
          that end-to-end. <strong>Honest limit:</strong> the signer is the coordinator, a party
          with a stake in the outcome — so this is tamper-<em>evident</em> integrity and
          user-centred reference, <em>not</em> neutral-witness dispute evidence. That is exactly
          why the rule engine's RISKCAL-004 won't accept it for a malicious-server claim, and why
          countersigned / notarised evidence is named as future work (paper §7).
        </div>
      </details>
      {isLoading && <div>Loading…</div>}
      {!isLoading && blocks.length === 0 && (
        <div style={{ color: 'var(--muted)', fontSize: 12 }}>
          No chain blocks yet. Run a round to append.
        </div>
      )}
      <button onClick={() => verify.mutate()} disabled={verify.isPending}>
        {verify.isPending ? 'Verifying…' : 'Verify chain'}
      </button>
      {verify.data && (
        <div style={{ marginTop: 8 }} className={verify.data.ok ? 'severity-GREEN' : 'severity-RED'}>
          {verify.data.ok ? '✓ OK ' : '✗ FAIL '}
          ({verify.data.n_blocks} block{verify.data.n_blocks === 1 ? '' : 's'})
          {verify.data.errors?.length > 0 && (
            <ul style={{ fontSize: 11 }}>
              {verify.data.errors.map((e, i) => <li key={i}>{e}</li>)}
            </ul>
          )}
        </div>
      )}
      <ul style={{ listStyle: 'none', paddingLeft: 0, marginTop: 12, fontSize: 11, fontFamily: 'monospace' }}>
        {blocks.map((b) => (
          <li key={b.round} style={{ marginBottom: 6 }}>
            <strong>round {b.round}</strong>{' '}
            {b.partial_round && <span className="badge AMBER">partial</span>}
            <div style={{ color: 'var(--muted)' }}>{b.timestamp_utc}</div>
            <div style={{ color: 'var(--muted)' }}>self: {b.block_sha256.slice(0, 16)}…</div>
            <div style={{ color: 'var(--muted)' }}>prev: {b.prev_block_sha256.slice(0, 16)}…</div>
          </li>
        ))}
      </ul>
    </div>
  );
}
