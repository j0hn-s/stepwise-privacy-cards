import React from 'react';

/**
 * Orients the reviewer before they touch anything: what this dashboard is, what a
 * round actually does, and — the question every careful reader asks — whether
 * attacks run live. It is the same harness as the paper and `make eval` (one
 * source of truth), so what you dial in here is byte-identical to a committed
 * result record. Collapsible so it informs without dominating.
 */
export function AboutPanel() {
  return (
    <details open className="panel" style={{ padding: 12 }}>
      <summary style={{ cursor: 'pointer', fontWeight: 700 }}>
        What this dashboard shows (and what it doesn't)
      </summary>
      <div style={{ fontSize: 13, color: 'var(--fg)', marginTop: 8, lineHeight: 1.5 }}>
        <p style={{ margin: '4px 0' }}>
          This is an interactive front-end over the <strong>same evaluation harness</strong> the
          paper and <code>make eval</code> use — not a separate demo. You dial in a deployment
          (model, cross-silo topology, DP knobs, threat profile); the dashboard runs the{' '}
          <strong>real cross-silo federated-learning mechanism</strong> and assembles the
          stepwise privacy card from it. Because the config hash is derived in one place, what
          you run here is bit-for-bit reproducible against the committed result records.
        </p>
        <p style={{ margin: '8px 0 4px' }}><strong>What each training round does</strong> (the step-through, right):</p>
        <ol style={{ margin: '0 0 4px 18px', fontSize: 12, color: 'var(--muted)' }}>
          <li>read each silo's authorised patient pods (consent checked by the rule engine);</li>
          <li>per-silo local SGD with <em>per-example</em> gradient clipping;</li>
          <li>add Gaussian DP noise (σ) — genuine DP-SGD;</li>
          <li>coordinator does sample-weighted FedAvg over the contributing silos;</li>
          <li>the rule engine re-evaluates the resulting card state;</li>
          <li>an audit-trailed result record is written (config hash);</li>
          <li>a coordinator hash-chain block is appended and verified.</li>
        </ol>
        <p style={{ margin: '8px 0 4px' }}>
          <strong>Are we attacking live? No — by design.</strong> The dashboard runs the privacy{' '}
          <em>mechanism</em> live and reports the analytic per-silo ε live, but it does{' '}
          <strong>not</strong> run the membership-inference / shadow-pool attacks in the browser:
          a single empirical worst-record TPR needs <em>hundreds</em> of full shadow-model
          trainings (hours of compute). So the <strong>empirical</strong> attack rates — the
          headline privacy number, and what the rule engine's RISKCAL-002 compares against — come
          from the pre-computed offline campaign (shown in the saturation panel). Same harness,
          same seeds, same config hash: the live mechanism and the offline calibration are two
          views of one computation, which is exactly the reporting discipline the paper argues for.
        </p>
        <p style={{ margin: '8px 0 0', color: 'var(--muted)', fontSize: 12 }}>
          <strong>To what end:</strong> so a practitioner or reviewer can interrogate how a
          deployment's privacy is <em>composed</em>, see <em>how</em> risk is assigned (the rule
          engine, below), and watch scalar ε and empirical risk diverge — the paper's thesis,
          made tangible.
        </p>
      </div>
    </details>
  );
}
