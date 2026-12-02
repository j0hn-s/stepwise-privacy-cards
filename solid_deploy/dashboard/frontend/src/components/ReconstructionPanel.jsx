import React from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  ResponsiveContainer, LineChart, Line, XAxis, YAxis, Tooltip, Legend,
  CartesianGrid, ReferenceLine,
} from 'recharts';
import { api } from '../lib/api.js';

/**
 * Gradient-inversion reconstruction distance vs DP noise σ (SQ-1b) — the
 * "distance between an attacker's reconstruction and the actual input". Cosine
 * distance is the standard, scale-invariant measure for gradient-inversion
 * reconstruction; distance → 1 means no recovery. Precomputed (a full inversion
 * optimisation per target is not a live operation), so this reads the committed
 * SQ-1b record. It is the empirical anchor for the rule engine's COMP-GRADINV-001.
 */
export function ReconstructionPanel() {
  const { data, isLoading, error } = useQuery({
    queryKey: ['gradient-inversion'],
    queryFn: () => api.gradientInversion(),
  });

  if (isLoading) return <div>Loading reconstruction curve…</div>;
  if (error) return <div style={{ color: 'var(--red)' }}>{String(error.message)}</div>;
  if (!data.available) {
    return (
      <div>
        <h3 style={{ margin: '0 0 8px' }}>Reconstruction distance vs DP noise</h3>
        <p style={{ fontSize: 12, color: 'var(--muted)' }}>{data.note}</p>
      </div>
    );
  }

  const rows = data.points.map((p) => ({
    sigma: p.sigma,
    cosine: p.cosine_distance,
  })).filter((p) => p.cosine != null);
  const thr = data.cosine_success_threshold;

  return (
    <div>
      <h3 style={{ margin: '0 0 4px' }}>Reconstruction distance vs DP noise (gradient inversion, SQ-1b)</h3>
      <p style={{ fontSize: 12, color: 'var(--muted)', margin: '0 0 8px' }}>{data.note}</p>
      <div style={{ height: 240 }}>
        <ResponsiveContainer>
          <LineChart data={rows} margin={{ top: 8, right: 16, bottom: 28, left: 12 }}>
            <CartesianGrid strokeDasharray="3 3" />
            <XAxis dataKey="sigma" type="number" domain={['dataMin', 'dataMax']}
                   label={{ value: 'DP noise multiplier σ', position: 'insideBottom', offset: -14 }} />
            <YAxis domain={[0, 1]}
                   label={{ value: 'cosine distance (1 = no recovery)', angle: -90, position: 'insideLeft', style: { textAnchor: 'middle' } }} />
            <Tooltip />
            <Legend verticalAlign="top" height={24} />
            {thr != null && (
              <ReferenceLine y={thr} stroke="var(--muted)" strokeDasharray="4 4"
                             label={{ value: `success threshold ${thr}`, fontSize: 10, position: 'insideTopRight' }} />
            )}
            <Line type="monotone" dataKey="cosine" name="reconstruction distance (cosine)"
                  stroke="var(--red)" strokeWidth={2} dot={{ r: 3 }} />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <p style={{ fontSize: 11, color: 'var(--muted)', margin: '4px 0 0' }}>
        At σ=0 the reconstruction is close to the real input (distance ≈ 0.09 — leakage); any
        σ≥0.5 pushes it to ≈1 (defeated). Reading: modest DP noise removes the gradient-inversion
        surface — which is exactly what COMP-GRADINV-001 encodes.
      </p>
    </div>
  );
}
