# Cross-IdP federation dashboard

Interactive, modular dashboard for the medical-CPS FL deployment. FastAPI
backend (Python, class-based views, SSE for live events) + plain-JS
React frontend (no TypeScript, per project direction).

## Run it (two terminals)

From the repo root:

```bash
make dashboard-install     # one-time: backend pip deps + frontend npm install
make dashboard-backend     # terminal 1 → FastAPI at http://localhost:8001 (try /docs)
make dashboard-frontend    # terminal 2 → React UI at http://localhost:5173
```

Open http://localhost:5173. The Vite dev server proxies `/api/*` to the backend
on :8001. The backend runs the **same** `flta_eval.runners` pipeline as the
notebooks and `make eval` (single source of truth), so a "Run round" in the UI
produces the same cross-silo, per-example-DP-SGD, weighted-FedAvg result and
hash-chain a notebook would — guaranteed by a backend test (`test_single_source_
of_truth.py`). Keep the round count modest in the VariablePanel for snappy
interaction; the paper budget (T=200) is slow by design.

Backend test suite: `cd backend && pytest tests/` (13 tests).

See [`docs/specifications/DASHBOARD_DESIGN.md`](../../docs/specifications/DASHBOARD_DESIGN.md)
for the design specification — including the load-bearing visual decision
that the SaturationPanel must NOT depict instance count as monotonically
privacy-improving (per Hu et al. arXiv:2407.19119, 2024; Sun et al.
arXiv:2503.09414, 2025).

## Architecture

```
solid_deploy/dashboard/
├── backend/
│   ├── app/
│   │   ├── main.py                 FastAPI entrypoint + CORS + SSE
│   │   ├── config.py               Settings (paths, CSS instance URLs)
│   │   ├── routes/                 Class-based view modules
│   │   │   ├── round.py            POST /api/round/run, GET /api/round/{n}
│   │   │   ├── pods.py             GET /api/pods, GET /api/pods/{subject_id}
│   │   │   ├── chain.py            GET /api/chain, POST /api/chain/verify
│   │   │   ├── rules.py            POST /api/rules/evaluate-card,
│   │   │   │                       POST /api/rules/project-residual
│   │   │   ├── card.py             GET /api/card (the worked example)
│   │   │   └── saturation.py       GET /api/saturation/{n_instances}
│   │   ├── services/               Adapters into flta_eval modules
│   │   │   ├── harness.py          FL training step orchestration
│   │   │   ├── pods_service.py     Pod federation queries
│   │   │   ├── chain_service.py    Hash chain ops
│   │   │   ├── rules_service.py    Rule engine invocation
│   │   │   └── saturation.py       Two-line user-vs-per-record curve
│   │   └── models/                 Pydantic schemas
│   │       ├── round.py
│   │       ├── pod.py
│   │       ├── chain.py
│   │       └── rules.py
│   ├── tests/
│   │   ├── unit/                   Per-route + per-service unit tests
│   │   └── integration/            End-to-end against live federation
│   ├── pyproject.toml
│   └── README.md
└── frontend/
    ├── src/
    │   ├── App.jsx                 Top-level component
    │   ├── index.jsx               React root
    │   ├── components/             One module per panel
    │   │   ├── Header.jsx
    │   │   ├── VariablePanel.jsx
    │   │   ├── InstanceColumn.jsx
    │   │   ├── PodRow.jsx
    │   │   ├── RoundStepper.jsx
    │   │   ├── RuleEnginePanel.jsx
    │   │   ├── ChainViewer.jsx
    │   │   ├── SaturationPanel.jsx
    │   │   └── EvidencePanel.jsx
    │   └── lib/
    │       ├── api.js              Fetch wrappers over the FastAPI routes
    │       └── sse.js              EventSource helpers
    ├── public/
    │   └── index.html
    ├── package.json
    └── vite.config.js
```

## Running locally

Backend:

```bash
cd solid_deploy/dashboard/backend
../../../.venv/bin/pip install -e .
../../../.venv/bin/uvicorn app.main:app --reload --port 8001
```

Frontend (requires Node 18+):

```bash
cd solid_deploy/dashboard/frontend
npm install
npm run dev      # opens http://localhost:5173 with HMR
```

The backend reads from the local pod federation under `pods/` and the
hash-chain blocks under `results/hashchain/`. To exercise live CSS, also
run `make solid-up` and `make solid-populate` from the repo root.

## Tests

Backend: `pytest backend/tests/`. Frontend: `npm test` (Vitest unit) and
`npm run e2e` (Playwright; requires CSS stack running for the saturation
panel test).
