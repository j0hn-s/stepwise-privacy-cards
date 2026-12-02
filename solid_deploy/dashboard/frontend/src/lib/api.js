/**
 * Fetch wrappers over the FastAPI backend.
 *
 * The dev server proxies /api/* to http://localhost:8001 (see
 * vite.config.js). All wrappers throw on non-2xx responses so that
 * react-query's error handling fires.
 */

const ROOT = '/api';

async function get(path) {
  const r = await fetch(`${ROOT}${path}`);
  if (!r.ok) throw new Error(`GET ${path} -> ${r.status}: ${await r.text()}`);
  return r.json();
}

async function post(path, body) {
  const r = await fetch(`${ROOT}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
  });
  if (!r.ok) throw new Error(`POST ${path} -> ${r.status}: ${await r.text()}`);
  return r.json();
}

// ── Endpoints ──────────────────────────────────────────────────────────

export const api = {
  health: () => get('/health'),

  // Pods
  listPods: ({ instanceIndex, expectedInclusion, limit } = {}) => {
    const params = new URLSearchParams();
    if (instanceIndex != null) params.set('instance_index', instanceIndex);
    if (expectedInclusion != null) params.set('expected_inclusion', expectedInclusion);
    if (limit != null) params.set('limit', limit);
    return get(`/pods?${params}`);
  },
  podDetail: (subjectId) => get(`/pods/${encodeURIComponent(subjectId)}`),

  // Chain
  listChainBlocks: () => get('/chain'),
  verifyChain: () => post('/chain/verify'),

  // Rules
  ruleCatalog: () => get('/rules/catalog'),
  evaluateCard: (overrides) => post('/rules/evaluate-card', overrides || {}),
  projectResidual: (subjectId) =>
    get(`/rules/project-residual/${encodeURIComponent(subjectId)}`),

  // Governance (SOLID-SCOPE-001 — roadmap item 6, "make the Solid
  // governance gate real")
  scopeRequirements: () => get('/rules/scope-requirements'),
  scopePreview: (subjectId, scope) =>
    post(`/rules/scope-preview/${encodeURIComponent(subjectId)}`, { scope }),

  // Card
  getCard: () => get('/card'),

  // Provenance / reproducibility
  listResults: () => get('/results'),
  gradientInversion: () => get('/gradient-inversion'),
  reproCheck: (config) => post('/repro/check', config),

  // Saturation
  getSaturation: () => get('/saturation'),

  // Round
  runRound: (config) => post('/round/run', config),
  // Convergence sweep: per-round accuracy + worst-silo ε by T, so the UI can
  // show how the training budget (T, local steps) changes utility and DP cost.
  convergence: (config) => post('/round/convergence', config),
};
