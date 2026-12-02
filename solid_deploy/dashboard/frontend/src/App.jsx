import React, { useState } from 'react';
import { Header } from './components/Header.jsx';
import { AboutPanel } from './components/AboutPanel.jsx';
import { VariablePanel } from './components/VariablePanel.jsx';
import { InstanceColumns } from './components/InstanceColumns.jsx';
import { RoundStepper } from './components/RoundStepper.jsx';
import { RuleEnginePanel } from './components/RuleEnginePanel.jsx';
import { ChainViewer } from './components/ChainViewer.jsx';
import { SaturationPanel } from './components/SaturationPanel.jsx';
import { ReconstructionPanel } from './components/ReconstructionPanel.jsx';
import { ReproducibilityPanel } from './components/ReproducibilityPanel.jsx';
import { EvidencePanel } from './components/EvidencePanel.jsx';
import { GovernancePanel } from './components/GovernancePanel.jsx';

export function App() {
  // Which top-level view is showing. 'governance' is scaffolding for
  // explaining the Solid integration to reviewers — deliberately kept
  // as its own tab (rather than mixed into the panel grid below) so it
  // can be dropped later by deleting this branch and the Header's tab
  // button, without touching the main dashboard at all.
  const [view, setView] = useState('dashboard');

  // Single source of truth for the user's dialled-in run config.
  const [config, setConfig] = useState({
    n_rounds: 2,
    client_steps: 1,
    client_batch_size: 16,
    clip_norm: 1.0,
    noise_multiplier: 0.5,
    n_instances: 3,
    threat_profile: 'honest-but-curious-server',
    secure_aggregation: false,
    sample_clients_per_round: null,
  });
  const [activeRoundSteps, setActiveRoundSteps] = useState([]);

  if (view === 'governance') {
    return (
      <div>
        <Header view={view} setView={setView} />
        <div style={{ padding: 16 }}>
          <GovernancePanel />
        </div>
      </div>
    );
  }

  return (
    <div className="app-grid">
      <Header view={view} setView={setView} />
      <section className="panel about" style={{ gridColumn: '1 / -1' }}>
        <AboutPanel />
      </section>
      <section className="panel vars">
        <VariablePanel config={config} setConfig={setConfig} />
      </section>
      <section className="panel columns">
        <InstanceColumns nInstances={config.n_instances} />
      </section>
      <section className="panel stepper">
        <RoundStepper config={config} steps={activeRoundSteps} setSteps={setActiveRoundSteps} />
      </section>
      <section className="panel rules">
        <RuleEnginePanel />
      </section>
      <section className="panel sat">
        <SaturationPanel />
      </section>
      <section className="panel recon" style={{ gridColumn: '1 / -1' }}>
        <ReconstructionPanel />
      </section>
      <section className="panel repro" style={{ gridColumn: '1 / -1' }}>
        <ReproducibilityPanel />
      </section>
      <section className="panel evid">
        <ChainViewer />
        <EvidencePanel />
      </section>
    </div>
  );
}
