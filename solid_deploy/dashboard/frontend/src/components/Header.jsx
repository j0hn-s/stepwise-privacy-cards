import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '../lib/api.js';

export function Header({ view, setView }) {
  const { data: evalResult } = useQuery({
    queryKey: ['rules', 'evaluate-card'],
    queryFn: () => api.evaluateCard(),
  });
  const sev = evalResult?.top_severity ?? '—';

  return (
    <header className="header">
      <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
        <div>
          <strong>FLTA dashboard</strong>{' '}
          <span style={{ color: 'var(--muted)' }}>
            cross-IdP federation over the worked-example BloodMNIST deployment
          </span>
        </div>
        <nav style={{ display: 'flex', gap: 4 }}>
          <TabButton active={view === 'dashboard'} onClick={() => setView('dashboard')}>
            Dashboard
          </TabButton>
          <TabButton active={view === 'governance'} onClick={() => setView('governance')}>
            Solid governance
          </TabButton>
        </nav>
      </div>
      <div className={`badge ${sev}`}>card status: {sev}</div>
    </header>
  );
}

function TabButton({ active, onClick, children }) {
  return (
    <button
      onClick={onClick}
      style={{
        padding: '4px 10px',
        borderRadius: 4,
        border: '1px solid var(--border)',
        background: active ? 'var(--accent)' : 'white',
        color: active ? 'white' : 'var(--fg)',
        cursor: 'pointer',
        fontSize: 12,
      }}
    >
      {children}
    </button>
  );
}
