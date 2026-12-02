import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '../lib/api.js';

const CLASS_RANK = {
  'reproducible-record': 0,
  'signed-record': 1,
  'countersigned-record': 2,
  'hash-chain-committed': 3,
  'notarised': 4,
};

const CLASS_DESCRIPTIONS = {
  'reproducible-record': 'Reproducible from config + seed + dataset hash. Not cryptographically signed.',
  'signed-record': 'Signed by the producing party (e.g. WebID-DPoP JWS).',
  'countersigned-record': 'Additionally signed by an independent second party.',
  'hash-chain-committed': 'Committed to an append-only log with periodic anchors.',
  'notarised': 'Anchored to a public ledger / notary for third-party attestation.',
};

export function EvidencePanel() {
  const { data: card, isLoading } = useQuery({
    queryKey: ['card'],
    queryFn: () => api.getCard(),
  });

  if (isLoading) return <div>Loading card evidence references…</div>;
  if (!card) return null;

  const artefacts = card?.assurance_targets?.required_artefacts ?? [];

  return (
    <div style={{ marginTop: 18 }}>
      <h3 style={{ margin: '0 0 6px' }}>Evidence references on the card</h3>
      <div style={{ fontSize: 12, color: 'var(--fg)', marginBottom: 8 }}>
        Every claim carries an <strong>evidence class</strong> — how much a reviewer should trust
        it, from <code>reproducible-record</code> (re-runnable) up to <code>notarised</code>. The
        rule engine grades each against what the threat profile needs (RISKCAL-004): a stronger
        adversary demands stronger evidence. Hover a class for its meaning. Schema 2.0; see{' '}
        <code>docs/specifications/EVIDENCE_SCAFFOLDING.md</code>.
      </div>
      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
        <thead>
          <tr style={{ borderBottom: '1px solid var(--border)' }}>
            <th style={{ textAlign: 'left' }}>Artefact</th>
            <th style={{ textAlign: 'left' }}>Class</th>
            <th style={{ textAlign: 'left' }}>Status</th>
          </tr>
        </thead>
        <tbody>
          {artefacts.map((a, i) => {
            const cls = a.evidence?.evidence_class;
            return (
              <tr key={i} style={{ borderBottom: '1px solid var(--border)' }}>
                <td style={{ padding: '4px 0' }}>{a.artefact}</td>
                <td title={cls ? CLASS_DESCRIPTIONS[cls] : ''}>
                  {cls ? <code>{cls}</code> : <span style={{ color: 'var(--muted)' }}>—</span>}
                </td>
                <td>{a.status}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
