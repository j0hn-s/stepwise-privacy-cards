# Cross-IdP federation dashboard — design specification

The dashboard is the visual companion to the empirical evaluation (SQ-2 in particular, but also SQ-5, SQ-6, and SQ-7). It is not a marketing artefact and not a demo; it is a step-by-step audit interface for the experiment, intended to be deployed locally by a reviewer or by a developer extending the work, who should be able to reproduce every result the paper reports and understand what each control does in terms of the underlying cryptographic protocol and statistical claim.

This document is the engineering specification for the dashboard. It is written before any code lands so the story the dashboard tells, the controls it exposes, and the visualisations it presents are settled before being implemented — and so that the controls cannot accidentally imply something the literature contradicts.

## 1. Scope

The dashboard supports:

- **Live integration with the running CSS instances.** It does not replay recorded sessions. The cross-IdP federation it shows is the one currently up under `make solid-up` (1 to 5 CSS instances, depending on operator-controlled deployment).
- **Step-by-step FL round visualisation.** A reviewer can pause execution at each stage of a round (client read → local training → DP-SGD clipping/noise → coordinator aggregation → rule engine evaluation → result record write → hash-chain block) and inspect what crossed the boundary at each stage.
- **Variable manipulation.** Sliders / inputs for: patient count (200–500), CSS instance count (1–5), σ (0.1–5.0), clipping norm (0.1–10.0), T (5–100), threat profile (honest-but-curious-server / malicious-server / malicious-client), device-class mix (slider per class).
- **Honest visualisation of non-monotonicity.** Per the saturation literature finding (`docs/SATURATION_SCAN.md`), more instances does **not** monotonically reduce per-record privacy risk. The dashboard must not depict it as if it does. This is the central design constraint.

The dashboard is **not** intended for end-user-facing audiences (patients reading their own pod's status, clinicians reading model trust claims). Those are different surfaces and would be separate engineering work.

## 2. Architecture

Per Q6, the stack is FastAPI + JS rather than Streamlit:

```
solid_deploy/dashboard/
├── backend/                FastAPI service
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py             ASGI entrypoint
│   │   ├── routes/             Class-based view modules
│   │   │   ├── round.py            POST /api/round/run, GET /api/round/{n}
│   │   │   ├── pods.py             GET /api/pods, GET /api/pods/{webid}
│   │   │   ├── chain.py            GET /api/chain, POST /api/chain/verify
│   │   │   ├── rules.py            GET /api/rules/fire, POST /api/rules/evaluate
│   │   │   └── card.py             GET /api/card, PATCH /api/card
│   │   ├── services/           Underlying clients (Flower harness, CSS clients, rule engine)
│   │   ├── models/             Pydantic models matching the schema 2.0 surfaces
│   │   └── config.py           CSS instance URLs, harness paths, dashboard-side seeds
│   ├── tests/
│   │   ├── unit/                   Per-route unit tests with mocked services
│   │   └── integration/            End-to-end against a 2-instance CSS stack
│   └── pyproject.toml
├── frontend/               React SPA in plain JavaScript (no TypeScript)
│   ├── src/
│   │   ├── App.jsx
│   │   ├── components/
│   │   │   ├── InstanceColumn.jsx       One column per running CSS instance
│   │   │   ├── PodRow.jsx               One row per simulated patient
│   │   │   ├── RoundStepper.jsx         Step-by-step pause-and-inspect control
│   │   │   ├── VariablePanel.jsx        Slider/input controls for σ, clip, T, etc.
│   │   │   ├── RuleEnginePanel.jsx      Live rule firings with severity colour
│   │   │   ├── ChainViewer.jsx          Hash-chain blocks with per-block verification
│   │   │   ├── SaturationPanel.jsx      Non-monotonic per-record privacy panel
│   │   │   └── EvidencePanel.jsx        Evidence-class hierarchy view per artefact
│   │   ├── lib/
│   │   │   ├── api.js                   Fetch wrappers against the FastAPI routes
│   │   │   └── store.js                 React Query for server state
│   │   └── tests/                       Vitest unit, Playwright e2e
│   └── package.json
└── docker-compose.yml      Brings up backend + frontend + (optionally) CSS stack
```

Routes follow REST conventions where possible; class-based views (per Q6) keep state and dependency-injection clean. Backend tests run `pytest`; frontend tests run `vitest` + `playwright`.

## 3. The screen layout

A single-page interface with five panels arranged in a 12-column grid:

```
┌──────────────────────────────────────────────────────────────────────────┐
│  Header — deployment summary, current round, deployment-state badge      │
├──────────┬───────────────────────────────────────┬───────────────────────┤
│ Variable │  Instance columns (1–5)               │  Round stepper        │
│ panel    │  ────────────                         │  ────────────         │
│ ─────    │  CSS-1   CSS-2   CSS-3                │  Step 1: pod read     │
│ patients │  pod-001 pod-101 pod-201              │  Step 2: local train  │
│ σ        │  pod-002 pod-102 pod-202              │  Step 3: clip+noise   │
│ clip     │   …       …       …                   │  Step 4: aggregate    │
│ T        │                                       │  Step 5: rules        │
│ profile  │  Live colour: green = transmitting,   │  Step 6: record write │
│ devices  │  amber = withholding, red = down      │  Step 7: chain block  │
│          │                                       │  [⏸ pause] [▶ play]  │
├──────────┼───────────────────────────────────────┴───────────────────────┤
│ Rule-engine panel — live rule firings, severity colour, full text       │
├──────────────────────────────────────────────────────────────────────────┤
│ Saturation panel — the per-record privacy story across instance counts │
│   ─ worst-record TPR vs instance count, plotted live, with literature   │
│     citations as tooltips                                                │
│   ─ a non-monotonic curve is *expected* and should be highlighted with  │
│     an annotation when observed                                          │
├──────────────────────────────────────────────────────────────────────────┤
│ Evidence panel — for each card artefact, evidence_class + verify result │
└──────────────────────────────────────────────────────────────────────────┘
```

The header carries a single-glance status badge: GREEN/AMBER/RED matching the rule-engine overall verdict on the current card state.

## 4. The saturation story — visual design

This is the load-bearing visual decision for the dashboard. It must match what the literature actually says, not what users expect.

### 4.1 What the literature says (recap)

Per `docs/SATURATION_SCAN.md`:

- More sites is **not** monotonically privacy-improving at the per-record level [Hu et al. arXiv:2407.19119 (2024)].
- The minority-class effect dominates worst-record TPR in cross-silo regimes [Sun et al. arXiv:2503.09414 (2025)].
- The "privacy onion" mechanism explains plateauing rather than falling worst-record TPR [Carlini NeurIPS 2022].
- DP-FL composition gives user-level amplification with more clients, **not** per-record amplification, for cross-silo regimes where a subject lives in one or two silos [Geyer 2017; Zheng 2021; Girgis 2022].

### 4.2 What the dashboard must therefore do

The SaturationPanel renders **two** lines on the same axis:

1. **User-level ε bound** (downward-trending) — the composition-amplification curve as instance count grows. Labelled clearly as "user-level (amplification)".
2. **Worst-record TPR** (often flat or non-monotonic) — measured by LiRA against the current configuration. Labelled clearly as "per-record (empirical)".

The visual difference between the two lines is the central insight the dashboard communicates: composition amplification is real but operates on a different unit than per-record vulnerability. A user who slides the instance-count slider upwards will see the user-level line fall while the per-record line stays roughly flat or moves non-monotonically. **This is the story.** A user who concludes "more sites = more private" from the dashboard would be drawing exactly the wrong lesson.

### 4.3 What the dashboard must NOT do

- It must not depict instance count as monotonically privacy-improving via a single curve.
- It must not visually conflate user-level and per-record privacy by plotting them on the same scale without distinguishing labels.
- It must not allow the rule engine's `pod_count`-related rules to relax (i.e., a per-record privacy threshold can never become *easier* to meet just because more sites have joined). This is enforced at the rule level, not just visually.

### 4.4 Tooltips and inline explanations

Every control and every visualisation carries an inline explanation reachable through hover or click. The text is academic-but-readable and cites the relevant literature. Examples:

- **Hovering "σ" slider**: "Noise multiplier in DP-SGD. Increasing σ adds more Gaussian noise to each clipped gradient before aggregation. A larger σ tightens the DP ε bound but typically reduces model utility. [Abadi et al., CCS 2016]"
- **Hovering "clipping norm" slider**: "Per-client gradient clipping threshold. Increases the sensitivity bound that DP-SGD adds noise relative to. Lower clipping = stronger DP bound for a fixed σ, but more aggressive truncation of legitimate gradients. [Abadi et al., CCS 2016; Opacus documentation]"
- **Hovering "instance count" slider**: "Number of CSS instances hosting the patient pod federation. More instances ≠ more privacy at the per-record level [Hu et al. 2024; Sun et al. 2025]; the panel below distinguishes user-level amplification from per-record vulnerability."
- **Hovering "threat profile" selector**: "The adversary model the calibration is against. Honest-but-curious vs malicious-server shifts the operationally meaningful ε* by ≈2× [Boenisch et al. EuroS&P 2023, §5]."

## 5. Step-by-step round inspection

The RoundStepper allows the reviewer to pause execution at each phase of a single FL round and inspect what was sent over the wire.

The seven steps shown:

1. **Pod read** — the FL client GETs each authorised pod's data resource. Visualises which pods are being read, the WAC/ACP rules the request matched, and the consent receipt JWS that authorised it.
2. **Local training** — each client trains its local model on its pod's slice for the configured number of local epochs. Visualises per-client loss curves.
3. **Clipping and noise (DP-SGD)** — gradients are clipped at the configured norm and Gaussian noise is added. Visualises pre/post histograms of update magnitudes.
4. **Coordinator aggregation** — clipped+noised updates are summed. If TEE is enabled, this happens inside the enclave and an attestation document is produced. Visualises the attestation PCR0 measurement and verification result.
5. **Rule engine evaluation** — the engine reads the updated card and fires any applicable rules. Visualises the rule firings and severities.
6. **Result record write** — the round's data is committed to `results/sq*/`. Visualises the audit-trail five-tuple (config-hash, seed, dataset-hash, timestamp, commit).
7. **Hash-chain block** — the coordinator appends a block to the chain. Visualises the block contents, the previous-block hash, and the live verification result.

Each step exposes a JSON inspector with the actual payload that crossed the boundary at that stage. A reviewer can copy the JSON for offline inspection. This is what makes the dashboard a step-by-step audit interface rather than a demo.

## 6. Integration with the harness

The dashboard does not re-implement the FL harness. It calls the harness through the FastAPI backend, which in turn imports `flta_eval` modules:

- `flta_eval.fl` for the round runner (the Flower client/server).
- `flta_eval.attacks` for live attack evaluation.
- `flta_eval.evidence` (forthcoming) for signing and chain operations.
- `flta_eval.rules` for the rule engine.
- `yaps.engine.risk_engine` (privacy-explorer parent repo) for canonical schema 2.0 evaluation.

This keeps a single source of truth for every metric the dashboard shows. A discrepancy between the dashboard and `make eval` is a bug, not a different mode of computation. Tests enforce this by running the same scenario through both paths and confirming bit-for-bit equality (modulo timestamps).

## 7. Test discipline

Per Q6 the dashboard ships with explicit functional and unit tests:

- **Backend unit tests** (`backend/tests/unit/`): one per route, with services mocked. Confirm request validation, response shape, error handling.
- **Backend integration tests** (`backend/tests/integration/`): end-to-end against a 2-instance CSS stack (Docker Compose), with the harness running. Confirm a full FL round produces the expected schema 2.0 card update and chain block.
- **Frontend unit tests** (`frontend/src/tests/unit/`): Vitest. One test per non-trivial component.
- **Frontend e2e tests** (`frontend/src/tests/e2e/`): Playwright. Tests that exercise the saturation panel specifically — confirm that sliding instance count from 1 → 5 shows the two-line distinction and *not* a single monotonically improving curve. This guards the load-bearing visual design.

## 8. What this dashboard does NOT include

To pre-empt scope creep:

- No user authentication for the dashboard itself. It is a local-development interface; if it ever needs to be hosted, an authentication layer is the operator's choice. The dashboard backend logs would need to be scrubbed of patient-identifying content if hosted; not done at the local-development level.
- No multi-experiment comparison view. One deployment configuration at a time.
- No write-back to the patient pods from the dashboard UI. Pods are read-only from the dashboard's perspective; only the harness writes to them, and only through the CSS HTTP interface.
- No production-deployment story. The dashboard ends at the developer's laptop. Hosting it as a multi-tenant service is a separate engineering project named in `docs/specifications/SPEC_GAPS.md`.

## 9. Settled decisions

- **Frontend language**: plain JavaScript with React (no TypeScript).
- **Frontend framework**: React (`.jsx` files). Component model fits the panel layout naturally; mature testing tooling.
- **Real-time updates**: Server-Sent Events (SSE) from the FastAPI backend to the frontend. FastAPI handles SSE cleanly; the dashboard's update patterns are server-push without bidirectional state.

The Python-side surface (backend + tests + dashboard build orchestration) is the substantive engineering home. The React frontend is a thin presentation layer that calls into the Python backend; backend test coverage carries most of the correctness load.

## 10. References

The literature anchoring this design's central visual decision:

- **Hu et al., arXiv:2407.19119 (2024)** — closest measurement of privacy non-monotonicity in client count.
- **Sun et al., arXiv:2503.09414 (2025)** — minority-class effect dominating worst-record TPR.
- **Carlini et al., NeurIPS 2022 (Privacy Onion)** — mechanism for worst-record TPR plateau.
- **Geyer, Klein, Nabi, arXiv:1712.07557 (2017)** — user-level DP-FL.
- **Zheng et al., 2021 (Federated f-DP)** — composition amplification at user level.
- **Girgis et al., 2022** — user-level amplification bounds.
- **Boenisch et al., EuroS&P 2023 §5** — threat-profile-shift effects on operational ε*.
- **Abadi et al., CCS 2016** — DP-SGD foundations; referenced in tooltips for σ and clipping.

---

*Last updated: 2026-06-03. Update when the visual design shifts or when a new control / panel is added to the dashboard.*
