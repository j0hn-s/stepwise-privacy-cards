import React, { useState } from 'react';
import {
  ResponsiveContainer, LineChart, Line, XAxis, YAxis, Tooltip, CartesianGrid,
} from 'recharts';
import { streamRound } from '../lib/sse.js';

/**
 * Step-by-step FL round visualisation. The "run" button kicks off an
 * SSE stream from /api/round/run; each step arrives as a separate
 * event and is appended to the list with its payload.
 *
 * This is the most interactive component — a user dials in the config
 * via the VariablePanel, clicks run here, and watches the steps
 * arrive.
 */
export function RoundStepper({ config, steps, setSteps }) {
  const [streaming, setStreaming] = useState(false);
  const [streamHandle, setStreamHandle] = useState(null);

  const run = () => {
    setSteps([]);
    setStreaming(true);
    const handle = streamRound(config);
    setStreamHandle(handle);
    handle.onMessage((event) => {
      setSteps((prev) => [...prev, event]);
      if (event.event === 'chain-block') {
        setStreaming(false);
        handle.close();
      }
    });
    handle.onError(() => {
      setStreaming(false);
    });
  };

  const stop = () => {
    streamHandle?.close();
    setStreaming(false);
  };

  // The aggregate / result step carries the per-round accuracy curve; chart it so
  // "what happens each round" is visible, not buried in a JSON blob.
  const roundsStep = steps.find((s) => s.payload && Array.isArray(s.payload.rounds));
  const curve = (roundsStep?.payload?.rounds || []).map((r) => ({
    round: r.round_index + 1,
    accuracy: r.test_accuracy,
  })).filter((p) => p.accuracy != null);

  return (
    <div>
      <h3 style={{ margin: '0 0 12px' }}>FL round step-through</h3>
      <button className="primary" disabled={streaming} onClick={run}>
        {streaming ? 'Running…' : 'Run round'}
      </button>{' '}
      <button disabled={!streaming} onClick={stop}>Stop</button>

      {curve.length > 1 && (
        <div style={{ height: 200, marginTop: 12 }}>
          <div style={{ fontSize: 12, color: 'var(--muted)' }}>Test accuracy per round (utility as training proceeds)</div>
          <ResponsiveContainer>
            <LineChart data={curve} margin={{ top: 8, right: 16, bottom: 28, left: 12 }}>
              <CartesianGrid strokeDasharray="3 3" />
              <XAxis dataKey="round" type="number" allowDecimals={false}
                     domain={['dataMin', 'dataMax']}
                     label={{ value: 'training round (T)', position: 'insideBottom', offset: -14 }} />
              <YAxis domain={[0, 1]}
                     label={{ value: 'test accuracy', angle: -90, position: 'insideLeft', style: { textAnchor: 'middle' } }} />
              <Tooltip />
              <Line type="monotone" dataKey="accuracy" stroke="var(--accent)" strokeWidth={2} dot={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}

      <ol style={{ marginTop: 12, paddingLeft: 18 }}>
        {steps.map((s, i) => (
          <li key={i} style={{ marginBottom: 8 }}>
            <strong>{s.step}</strong>{' '}
            <span style={{ color: 'var(--muted)' }}>{s.description}</span>
            {s.payload && Object.keys(s.payload).length > 0 && (
              <pre style={{
                background: '#f5f5f5', padding: 6, fontSize: 11,
                margin: '4px 0', maxHeight: 120, overflow: 'auto',
              }}>
                {JSON.stringify(s.payload, null, 2)}
              </pre>
            )}
          </li>
        ))}
      </ol>

      {steps.length === 0 && !streaming && (
        <p style={{ color: 'var(--muted)', fontSize: 12 }}>
          Tune the variables on the left and click <em>Run round</em>.
          Each phase of the FL round (pod read → local SGD → DP-SGD
          clip+noise → aggregate → rule eval → result record → chain
          block) will appear here as it happens.
        </p>
      )}
    </div>
  );
}
