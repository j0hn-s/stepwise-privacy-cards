import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '../lib/api.js';

const TOOLTIPS = {
  noise_multiplier:
    'Noise multiplier σ in DP-SGD. Increases the Gaussian noise added to each clipped gradient. Tightens the DP ε bound but reduces model utility. [Abadi et al. CCS 2016]',
  clip_norm:
    'Per-client gradient L2 clipping threshold. Lower = stronger DP bound for fixed σ but more aggressive truncation. [Abadi et al. CCS 2016; Opacus]',
  n_rounds: 'Total FL rounds. Composition makes ε grow with rounds [Mironov RDP, CSF 2017; Gopi PRV, NeurIPS 2021].',
  client_steps: 'Local SGD steps per client per round. More steps = more divergence between clients = different MIA dynamics.',
  client_batch_size: 'Local mini-batch size. Larger = more stable gradients = (typically) easier MIA.',
  n_instances:
    'Number of CSS instances pods are distributed across (1–5). More instances ≠ more privacy at the per-record level [Hu et al. 2024; Sun et al. 2025]. See SaturationPanel below.',
  threat_profile:
    'Adversary model the calibration is calibrated against. Honest-but-curious vs malicious-server shifts ε* by ≈2× [Boenisch et al. EuroS&P 2023 §5].',
  secure_aggregation: 'When on, only the aggregate is observable to the coordinator. Eluded by Pasquini et al. CCS 2022 under inconsistency.',
};

function Slider({ name, label, value, min, max, step, onChange }) {
  return (
    <>
      <label title={TOOLTIPS[name]}>
        {label} <span style={{ color: 'var(--muted)' }}>({value})</span>
      </label>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(parseFloat(e.target.value))}
      />
    </>
  );
}

// The pinned paper operating point (the deployment shared across the SQ suite).
const PAPER_CONFIG = {
  n_rounds: 200, client_steps: 8, client_batch_size: 32, clip_norm: 1.0,
  noise_multiplier: 1.1, n_instances: 3, threat_profile: 'honest-but-curious-server',
  secure_aggregation: false, sample_clients_per_round: null,
};

export function VariablePanel({ config, setConfig }) {
  const set = (key) => (value) => setConfig({ ...config, [key]: value });

  return (
    <div>
      <h3 style={{ margin: '0 0 8px' }}>Run configuration</h3>

      <button onClick={() => setConfig({ ...config, ...PAPER_CONFIG })}
              title="Set the deployment operating point used by the paper's SQ suite (T=200, σ=1.1, clip=1.0, 8 local steps, 3 silos). The fingerprint below will then match the committed records."
              style={{ marginBottom: 10 }}>
        Reproduce paper operating point
      </button>

      <details style={{ marginBottom: 10 }}>
        <summary style={{ cursor: 'pointer', fontSize: 12, color: 'var(--muted)' }}>
          What do these variables mean?
        </summary>
        <ul style={{ fontSize: 11, color: 'var(--fg)', margin: '6px 0 0', paddingLeft: 16, lineHeight: 1.45 }}>
          {Object.entries(TOOLTIPS).map(([k, v]) => (
            <li key={k} style={{ marginBottom: 4 }}>
              <strong>{k.replace(/_/g, ' ')}:</strong> <span style={{ color: 'var(--muted)' }}>{v}</span>
            </li>
          ))}
        </ul>
      </details>

      <Slider name="n_instances" label="CSS instances"
              value={config.n_instances} min={1} max={5} step={1}
              onChange={set('n_instances')} />

      <Slider name="n_rounds" label="FL rounds (T)"
              value={config.n_rounds} min={1} max={200} step={1}
              onChange={set('n_rounds')} />

      <Slider name="client_steps" label="Local steps per round"
              value={config.client_steps} min={1} max={10} step={1}
              onChange={set('client_steps')} />

      <Slider name="client_batch_size" label="Local batch size"
              value={config.client_batch_size} min={4} max={64} step={4}
              onChange={set('client_batch_size')} />

      <Slider name="noise_multiplier" label="σ (DP noise)"
              value={config.noise_multiplier} min={0} max={3} step={0.1}
              onChange={set('noise_multiplier')} />

      <Slider name="clip_norm" label="Clipping norm"
              value={config.clip_norm} min={0.1} max={5} step={0.1}
              onChange={set('clip_norm')} />

      <label title={TOOLTIPS.threat_profile}>Threat profile</label>
      <select
        value={config.threat_profile}
        onChange={(e) => setConfig({ ...config, threat_profile: e.target.value })}
      >
        <option value="honest-but-curious-server">honest-but-curious-server</option>
        <option value="malicious-server">malicious-server</option>
        <option value="malicious-client">malicious-client</option>
        <option value="malicious-coalition">malicious-coalition</option>
      </select>

      <label title={TOOLTIPS.secure_aggregation} style={{ marginTop: 12 }}>
        <input type="checkbox"
               checked={config.secure_aggregation}
               onChange={(e) => setConfig({ ...config, secure_aggregation: e.target.checked })} />
        {' '}secure aggregation
      </label>

      <ConfigFingerprint config={config} />
    </div>
  );
}

/**
 * Live config fingerprint — makes the reproducibility story tangible: this run's
 * hash, and whether its deployment knobs match a committed record. Dial in the
 * paper's operating point (σ=1.1, clip=1.0, T=200, …) and it lines up with SQ-1a.
 */
function ConfigFingerprint({ config }) {
  const { data, isFetching } = useQuery({
    queryKey: ['repro-check', config],
    queryFn: () => api.reproCheck(config),
    keepPreviousData: true,
  });
  return (
    <div style={{ marginTop: 14, paddingTop: 10, borderTop: '1px solid var(--border)', fontSize: 11 }}>
      <div style={{ color: 'var(--muted)' }}>config fingerprint {isFetching ? '…' : ''}</div>
      <div style={{ fontFamily: 'monospace' }}>{data?.config_hash ? data.config_hash.slice(0, 16) + '…' : '—'}</div>
      {data?.matches?.length > 0 ? (
        <div className="severity-GREEN" style={{ marginTop: 4 }}>
          ✓ deployment knobs match {data.matches.map((m) => m.variant).join(', ')} — a re-run here reproduces it
        </div>
      ) : (
        <div style={{ color: 'var(--muted)', marginTop: 4 }}>
          no committed record shares these knobs (dial in the paper's operating point to match SQ-1a)
        </div>
      )}
    </div>
  );
}
