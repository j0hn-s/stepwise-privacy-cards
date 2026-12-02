# Status and open questions

A living record of the cross-silo / eight-SQ engineering effort. We iterate on the open
questions together; each increment updates this file. See the full plan in
`~/.claude/plans/the-previous-session-crashed-logical-iverson.md` and the topology design in
`docs/specifications/CROSS_SILO_TOPOLOGY.md`.

Framing (settled): the contribution is *a way to evaluate and verify an FL + DP deployment's
privacy claims*, framed around the Privacy Explorer / YAPS card schema (the conceptual basis,
kept explicit). Target venue: CPSIoTSec 2026. We are improving the engineering robustness as
we go, not only adding features.

## Done (increment 1 — substrate + cross-silo foundation)

- **Substrate robustness fix.** `flta_eval/fl.py` now selects the torch device via
  `FLTA_DEVICE` (default `cpu`). The Flower/Ray simulation was hanging indefinitely with
  PyTorch-on-MPS inside Ray workers; CPU is robust and, for the ~25k-param TinyCNN, no slower.
  Verified: a 3-silo / 2-round run completes in ~7 s.
- **Provenance fix.** `flta_eval/audit.py:git_commit` walked up to the wrong directory
  (`parents[3]` → home area) and silently returned `"uncommitted"`, so result records had no
  real commit. Now walks up to the `.git` root. Verified: records now carry the real hash.
- **Cross-silo topology (`flta_eval/silos.py`, new).** `plan_silos` assigns partition pods
  (patients-with-data) to 1–5 silos with unequal sizes (`preset` / `equal` / custom weights)
  and a per-silo device mix, then blends each silo's local-compute `FLConfig` from its
  members' device-class multipliers. `build_silo_pod_data` produces silo-pooled `pod_data` +
  a `subject_locator` for the attacks. Deterministic; verified re-plan is identical.
- **Per-silo training (`flta_eval/fl.py`).** `federated_train` gained an optional
  `configs_per_client` argument (one `FLConfig` per silo). `None` ⇒ byte-identical to before,
  so the existing callers are unaffected.
- **Docs.** `docs/specifications/CROSS_SILO_TOPOLOGY.md` (model + lineage + open questions);
  this status file.

## Done (increment 2 — runner foundation + first SQ slice)

- **Substrate validated.** `make integration` is 7/7 green on CPU after the device fix.
- **Runner foundation (`flta_eval/runners/`).** `spec.py` (`RunSpec` → silo plan → canonical
  config → derived seed namespace; dual ε via `analytic_epsilon`), `data.py` (single silo
  assembly), `train.py` (`train_release` cross-silo), `output.py`, `registry.py`
  (`@register` + lazy `load_runners`), `__init__.py`. Verified: config hash is deterministic
  and sensitive to knobs.
- **Device profiles gated.** `RunSpec.apply_device_profiles` (default False) → SQ-1/5 use a
  single config (controlled baseline; preserves shadow-target parity). SQ-7 will set it True.
- **First vertical SQ slice — SQ-1a (`runners/sq1_per_record.py`).** Released cross-silo model
  → shadow pool → per-record LiRA. Verified end-to-end at tutorial scale: writes a real
  `results/sq1/mia_per_record__SQ-1a__lira__*.json` with headline worst-record TPR@1e-3, the
  silo-level analytic ε alongside, a real `harness_commit`, and a matching config hash.

## Done (increment 3 — evidence + verification)

- **Hash-chain wiring (`runners/chain.py`).** `commit_rounds_to_chain` writes one signed block
  per FL round under `results/hashchain/<config_hash16>/`, infers partial rounds from each
  round's participating silos, and verifies the chain end-to-end (hard error on failure).
  Idempotent per config hash. Wired into the SQ-1a runner, which now references it as
  `hash-chain-committed` evidence. Verified: 3-block chain, independent re-verify clean.
- **O5 — honest Solid evidence framing (`flta_eval/evidence/limits.py`).** Machine-readable
  evidence-class hierarchy + what each class does *not* provide, written against Naman's
  critique (owner-deletable pods; signatures don't prevent selective disclosure; the
  coordinator chain is stake-holder-signed, not neutral; court-admissible witness =
  countersigned/notarised, future work).
- **RISKCAL-004 (`flta_eval/rules.py`).** Threat-profile-aware evidence sufficiency: silent on
  the honest-but-curious example card, fires AMBER for a malicious-server claim resting only
  on coordinator-signed evidence (verified). This operationalises the honest framing.
- **`.gitignore`** extended so generated `results/{hashchain,sq1_subject,sq6,sq7,sq8}` are not
  committed.

## Done (increment 4 — O4 availability & device dropout)

- **Per-record device dropout (`flta_eval/fl.py` + `silos.py`).** Each record carries its
  device class's `dropout_rate`; the FL client masks records per round (seeded, reproducible).
  Gated by `apply_device_profiles` (the SQ-7 treatment). A silo with many records rarely
  empties, so this is a utility/privacy effect, not a partial round.
- **Silo-level availability (`RunSpec.silo_outage_rate`).** An entire trust/CSS instance can
  be offline for a round (site connectivity) — decided *inside the client*, keyed on the
  stable partition-id, so it is reproducible regardless of the runtime's client ordering
  (an earlier strategy-side version was non-deterministic; fixed). This drives the hash
  chain's partial-round path (EVIDENCE_SCAFFOLDING Q-EVID-5).
- **`aggregate_fit`** now filters skipped/zero-survivor silos and records a gap-free
  (possibly fully-partial) round so the chain stays continuous.
- Verified: baseline (rate 0) unchanged → full participation; outage 0.4 → partial rounds,
  chain marks `partial_round` + unavailable silos, chain verifies, and the pattern is
  deterministic across re-runs.

## Done (increment 5 — headline SQ-5 runner)

- **`measure_per_record` refactor (`runners/sq1_per_record.py`).** Extracted the train →
  chain → shadow-pool → per-record-MIA measurement into one helper SQ-1a and SQ-5 both call,
  so the two SQs report the same numbers from the same code.
- **SQ-5 runner (`runners/sq5_scalar.py`).** Holds the topology fixed, sweeps three DP
  operating points (loose/default/tight), and reports whether the scalar-ε ordering agrees
  with the empirical worst-record-TPR ordering. Verified end-to-end: at tutorial scale the
  orderings DISAGREE (scalar `[tight, default, loose]` vs empirical `[default, loose, tight]`)
  — the C4 headline mechanism, reproduced over the cross-silo topology (magnitudes are noisy
  at tutorial scale; paper scale stabilises them). Registry: `sq1a`, `sq5`.

## Done (increment 6 — critique + SQ-5 rigour)

- **`docs/IMPLEMENTATION_CRITIQUE.md`** — persona-by-persona (DP/Opacus, MIA/LiRA, Flower,
  Solid, cross-silo theory) account of what an expert would challenge, with severity and
  response. Feeds paper §7 (C5). Top items: **A1** (local update is not per-example DP-SGD →
  the ε is not a sound guarantee; do not claim "Opacus PRV" until reconciled), **B1**
  (per-record MIA is silo-conditioned), **C1** (aggregation is unweighted, not sample-weighted
  FedAvg), **C2** (chain hashes per-round delta, not the attacked model).
- **SQ-5 significance hardening (`runners/sq5_scalar.py`).** Extracted a testable
  `assess_orderings`; a disagreement (or agreement) is only reported as *supported* when the
  worst-record TPR CIs of the configs that swap rank are disjoint. Tutorial scale (overlapping
  CIs) now self-labels "NOT statistically supported — illustrative only". Verified on
  synthetic cases. Directly answers "don't agree/disagree for the sake of it".

## Done (increment 7 — sound DP mechanism, weighted FedAvg, T grounding, dashboard rewire)

- **A1/A2 BUILT:** genuine per-example DP-SGD (Opacus `GradSampleModule`) + Opacus PRV
  per-silo accountant; `docs/specifications/DP_MECHANISM.md`.
- **C1 BUILT:** sample-weighted FedAvg [McMahan 2017]; `docs/specifications/AGGREGATION.md`
  justifies it and shows alignment with shadow-target parity, DP post-processing, the
  threat model, and the saturation/minority story.
- **T grounded empirically** (`scripts/convergence_probe.py` → `results/convergence_probe.json`):
  T=20 (and `client_steps=2`) were inherited from the old card and are far too small — at the
  8-step/150-round budget accuracy reaches ~0.54 and is still rising, while worst-silo ε is
  only ~2.0. Binding constraint is utility-under-noise, not ε. Recommendation pending user
  confirmation (see below).
- **Dashboard rewired to the runner.** `solid_deploy/dashboard/backend` now runs the *same*
  silo + per-example-DP-SGD + weighted-FedAvg + hash-chain pipeline via `flta_eval.runners`
  (single source of truth); 13 backend tests pass incl. a new config-hash equality guard.

## Done (increment 8 — SQ-6 TEE + grounded budget + dashboard convergence)

- **SQ-6 TEE module (`flta_eval/tee/`)** — `attest_aggregate` / `verify_receipt` with sim /
  mock / nitro backends; sim/mock are honestly labelled as NOT hardware-rooted (only nitro
  is). `runners/sq6_tee.py` runs the ablation: the enclave arm (secure aggregation) hides
  per-silo updates — removing the gradient-inversion surface — and attests each round;
  the no-TEE baseline exposes them. `python -m flta_eval.tee.verify_attestation <dir>` CLI.
  **8 inspectable tests pass** (`flta_eval/tee/tests/`: sim valid/unsigned, mock sign+verify,
  tamper rejected, wrong-key rejected, PCR0 pinning, sim-can't-masquerade, nitro-not-faked).
  Real Nitro slots in when the operator's enclave is live (AWS_DEPLOYMENT.md). Registry now:
  `sq1a`, `sq5`, `sq6`.
- **Training budget grounded + locked** at T=200 / 8 local steps (plateau ~0.63, ε≈2.4);
  RunSpec default updated, adjustable via the dashboard `POST /api/round/convergence`.
- Paper-scale SQ-1a re-running at the grounded budget (weighted FedAvg, 128 shadows).

## Done (increment 9 — SQ runner suite)

Registry serves **9 of 10 SQs**: sq1a, sq1b, sq1c, sq1d, sq2, sq3, sq5, sq6, sq8 (only sq7
pending — needs the shadow-parity extension). Real results so far:
- **SQ-2** (metadata fidelity): 500/500 pods exact firing-set match, 0 false inclusions/
  exclusions — paper-scale, deterministic, done.
- **SQ-3** (rule battery): 16/16 chains exact, all four COMP rules TPR=TNR=1.0 — done.
- SQ-1a/1d/5/6/8 validated structurally; paper-scale numbers pending the running campaign.

## Done (increment 10 — strong gradient inversion + SQ-7; full SQ suite)

- **SQ-1b RESOLVED — stronger attack built + validated.** Replaced the scipy/finite-difference
  inversion (which couldn't optimise a 2352-dim input) with the SOTA recipe: input optimised
  by Adam under **second-order autograd** (`create_graph=True`), matching loss selectable
  (`cosine` [Geiping], `l2`/DLG [Zhu], or `both`), + anisotropic TV + box + restarts. On a
  real BloodMNIST image it reconstructs to **17.3 dB at σ=0** (recognisable; cos≈0.01) and
  collapses to ~9.5 dB at σ=1.1 — a genuine σ-threshold for COMP-GRADINV-001. Running at
  paper scale now (released model T=200).
- **SQ-7 built with shadow-target parity.** `build_shadow_pool` + `make_shadow_train_fn`
  extended to carry per-silo device configs + dropout, sliced per shadow subset, so SQ-7's
  device treatment is mirrored in the shadows (no silent LiRA parity break). Runner sweeps
  three device mixes and reports the worst-record-TPR shift with CI-based significance
  (reusing SQ-5's `assess_orderings`). FL validation deferred (two paper-scale jobs running).
- **Full SQ runner suite registered (10/10):** sq1a, sq1b, sq1c, sq1d, sq2, sq3, sq5, sq6,
  sq7, sq8.

## Done (increment 11 — SQ-1b resolved + notebook ports + Makefile)

- **SQ-1b — clean paper-scale result.** Strengthened SOTA inversion (Adam + second-order
  autograd, cosine/L2/both, restarts) evaluated at the round-0 threat surface against the
  clipped+noised transmitted gradient. Result: reconstructs at **σ=0 (cosine distance 0.086,
  PSNR 13 dB)** and is **defeated by any DP noise** (cosine → ~0.99 at σ≥0.5). Deployment
  σ=1.1 is well above the threshold ⇒ DP-SGD prevents inversion (anchors COMP-GRADINV-001).
  Cosine distance is the robust signal; PSNR's 15 dB line is secondary.
- **Notebook ports.** `sq1-calibration/01_mia_per_record_sweep` and
  `sq5-comparison/01_scalar_vs_stepwise` ported onto the runners (5 cells each, prose kept,
  no deleted-API calls). They now produce byte-identical results to `make eval` + the
  dashboard.
- **Makefile.** `eval` cleaned (drops the broken 02/03, adds the omitted `04_sota`); new
  `eval-paper` runs every SQ runner at the paper budget via `scripts/run_sq.py`. Pending:
  port 02_gradient_inversion → SQ-1b and 03_canary_audit → SQ-1c; create sq1d/6/7/8 notebooks.

## ⚠ Needs attention (surfaced by the build)
- **SQ-1c canary audit** gives ε_lower=0 / 0 detections at tutorial scale (2 rounds, under-
  trained). Expected — it needs the paper budget (T=200) where the model memorises canaries.
  Will become informative at paper scale; not a bug.

## Open decisions (for the paper)

- **Training budget / T (needs confirm):** replace T=20 with a grounded budget. Proposed:
  `client_steps≈8`, `n_rounds≈150` (≈1.2k DP-SGD steps, worst-silo ε≈2.0, near the
  noise-limited plateau), reporting the convergence curve as a result. Confirm before we lock
  RunSpec defaults + re-launch paper-scale.
- **B1:** reframe "worst-record" honestly as silo-conditioned in the paper text (presentational).
- **SQ-7 shadow-target parity (note for the build):** SQ-7 sets `apply_device_profiles=True`
  (per-silo device configs + per-round dropout). For a valid LiRA, the shadow pool must mirror
  that treatment — but `attacks.build_shadow_pool` currently trains shadows with a single base
  config and no dropout. Building SQ-7 requires extending `build_shadow_pool` /
  `make_shadow_train_fn` to carry per-silo configs + dropout for each shadow's silo subset, or
  measuring the device-mix effect on utility + structural exposure rather than per-record MIA.
  Do not ship SQ-7 with a silent parity break.

## Next (proposed order)

1. Port the broken `sq1/01` + `sq5/01` notebooks onto the runners; fix the `eval` target set.
2. SQ-7 (silo-composition sweep, `apply_device_profiles=True`, optional `silo_outage_rate`),
   subject-MIA (SQ-1d), SQ-8, then SQ-6 (TEE — real Nitro path lands as the operator's AWS
   instance comes online).
3. Dashboard over the runner (silo + σ + outage sliders, saturation panel); multi-seed +
   paper-scale (re-prepare at 100).

## Resolved (2026-06-04)

- **O1 — DP reporting. RESOLVED.** Report *both*: the silo-level analytic ε (mechanism number)
  alongside the empirical per-record / per-subject TPR, with the **empirical per-record
  measurement as the headline privacy metric**. This is the paper's thesis — ε is not the
  privacy score. The runner records both; no single "true" ε is claimed.
- **O2 (sizes) — RESOLVED.** Headline 3-silo run sized **50/30/20** of 100 partition patients.
  Per-silo device mix still uses the default (`hospital-server` 0.5 / `edge-gateway` 0.3 /
  `wearable-simulator` 0.2) across all silos — refine later if we want larger silos to be
  more server-heavy.
- **O3 — RESOLVED.** Paper scale = **100 partition pods**. Re-prepare with
  `python scripts/prepare.py --n-partition-pods 100` before pinning numbers.
- **O7 — RESOLVED.** Keep the `flta_eval` package name this round; rename is a later mechanical
  pass.

## Open questions (need your input)

Priority order. The ones marked **(blocks paper numbers)** must be settled before we pin
headline results.

- **O4 — Per-round device dropout. RESOLVED + BUILT.** See increment 4 (per-record device
  dropout + silo-level availability, both deterministic; partial-round chain validated).
- **O5 — Solid evidence claim (Naman's feedback).** Pod owners can delete/modify pod data and
  signatures only partially help; pods are reliable for access control + user reference, not
  as dispute evidence. Agreed direction: frame signed consent + hash-chain as user-centred
  reference + partial integrity, and name neutral-witness / external notarisation as future
  work. Confirm, and say whether to add a short "evidence limits" note to the card/evidence
  modules now or only in the paper.
- **O6 — Within-silo granularity.** Collapsing a silo's device mix to one blended profile vs a
  heavier hierarchical device→silo→global aggregation. Is the blended profile enough for the
  claims? (Current code uses the blend.)
- **O5 — Solid evidence framing. RESOLVED + BUILT.** See increment 3 (limits.py + RISKCAL-004).
- **O6 — within-silo granularity. RESOLVED.** Keep the pooled-silo + blended-device-profile
  model (consistent with the settled "silo = client, pooled patients" decision); full
  hierarchical device→silo→global aggregation is out of scope this round. Device effects are
  carried by the blended per-silo profile and (next) per-round dropout (O4).
- **O7 — `flta_eval` rename.** RESOLVED: keep for now (see Resolved).
- **O8 — Non-Ray FL execution path. (affects paper-scale wall-clock)** Flower's Ray-backed
  `start_simulation` costs ~7 s startup per run; the shadow pool pays it 64–128×. A small
  non-Ray in-process FedAvg (same math, same per-round records) would cut paper-scale
  wall-clock by ~10×. Build it before the paper-scale campaign, or accept the runtime and
  lean on the dashboard's async job queue + overnight `eval-paper`?

## Done (increment 12 — Ray reliability, dashboard reproducibility surface, subgroup framing; 2026-06-05)

- **Ray reliability (the thing that was blocking the paper-scale campaign).** Root-caused the
  long-standing "stuck at 0 % CPU for hours" hang to the missing metrics agent (minimal `ray`,
  not `ray[default]`), NOT concurrency. Three fixes in `flta_eval/fl.py`: `include_dashboard=False`;
  a SIGALRM watchdog + deterministic retry around `start_simulation` (self-heals a stalled sim);
  and a `num_cpus=4` cap with clean per-sim Ray (reuse via `keep_initialised` was tried and
  *reverted* — it bloats the object store and degrades). Steady rate proven flat (~52 s/sim
  isolated; ~90 s under campaign load). `integration_check` 8/8 incl. a new bit-for-bit
  reproducibility check. This (O8-adjacent) is why runs now complete unattended.
- **SQ-5 multi-seed campaign** rewritten over the canonical runner (was a divergent flat-100-pod
  / T=15 / RDP script) with incremental per-seed summary writes; running detached + caffeinated.
- **SQ-7 arm-specific ε** (gap B3): `analytic_epsilon` now derives per-silo from the blended
  device config — hospital-heavy ≈2.84 vs wearable-heavy ≈0.33 — verified.
- **Dashboard reproducibility surface.** AboutPanel (what's live vs precomputed); CSS-instance
  drill-down; interrogable rule engine (single-source `rule_catalog.py` → `/api/rules/catalog`);
  labelled chart axes + per-round accuracy curve; **ReconstructionPanel** (gradient-inversion
  cosine distance vs σ, from SQ-1b — the "distance to actual"); **ReproducibilityPanel**
  (`/api/results` index of committed records + config hashes + reproduction tiers).
- **Subgroup / fairness-of-privacy framing.** Paper §3/§6/§9; `subgroup_breakdown` wired into the
  SQ-1a result (lifts per-class strata); mapping in `HOLISTIC_RISK_AND_SUBGROUPS.md`. Real
  demographic strata scoped as governed future work (no special-category data processed).

## What's missing & open questions (2026-06-05 synthesis)

A consolidated list across everything discussed. Grouped; **(blocks paper)** marks items that
gate headline claims.

### Experiments / results
- **(blocks paper) SQ-5 headline verdict** — is the scalar-ε vs empirical worst-record ordering
  disagreement *statistically supported* (disjoint CIs) at paper scale, and stable across seeds?
  The 3-seed campaign is running; verdict pending.
- **(blocks paper) SQ-1d (subject-MIA)** and **SQ-7 (device-mix)** at paper scale — built + ε now
  arm-specific, but not yet run at scale (the campaign runs them after SQ-5 if time, else next).
- **SQ-1c canary audit** is non-binding (ε_lower=0 at σ=1.1) — must be presented as a limitation,
  or σ swept to find where it binds. Decision needed.
- **`make eval` end-to-end** — notebooks ported but not all executed against the new substrate
  (gap B5); SQ-6/1d/7/8 notebooks not yet created.
- **SQ-1a per-class stratum table** — compute + put in the paper (the subgroup empirical hook).

### Reproducibility (the open theme you raised)
- **Environment pinning / container** — no lockfile or Docker image yet; version drift would
  change results. Needed for others to reproduce faithfully.
- **Turnkey AWS reproduction path** — a parallel-runner + provision/run/teardown script (~$5–20
  per campaign). The practical route to paper scale without a powerful local box. Not built.
- **Non-Ray in-process FedAvg (O8)** — still the ~10× local-speed lever; would make local
  paper-scale reproduction feasible rather than hours/seed. Deferred; revisit given the
  reproducibility goal.
- **REPRODUCE guide** — document the tiers (local tutorial / local paper / AWS), expected
  runtimes, costs, and expected config hashes to verify against.

### TEE / AWS (operator-gated)
- **Real Nitro attestation run** — server + verifier + runner `nitro` path built; needs the
  operator to run on the EC2 host (build `.eif`, pin PCR0, `run_sq.py sq6 --tee-mode nitro`).
  Until then SQ-6 is honestly labelled sim/mock.

### Architecture / cards (mapped; mostly future)
- **`system_descriptor` block** — consolidate the practitioner's declared inputs (PET-enabled
  architecture, model, data type + use justification, network assumptions) into one inspectable
  surface. Placeholder shape only — needs working-group refinement.
- **`subgroup_breakdown` → card** — wired into the SQ-1a *result*; lift it into the card schema +
  a `RISKCAL-005` "disproportionate subgroup exposure" rule.
- **Holistic summary object** — assemble (chain residuals + empirical headline + worst subgroup +
  evidence-class floor) without a single learned score.
- **Working-group + IG consultation** — required before real demographic subgroups, richer card
  features, or any special-category data. Hard gate.

### Dashboard (remaining polish)
- **Interactive config-hash match** — show the dialled-in config's hash and whether it matches a
  committed record (makes "verify by hash" tangible). Next polish item.
- **Variable explanations** — per-slider tooltips (what σ, clip, T, threat profile mean) for the
  non-expert reviewer.
- **"Reproduce paper figure" action** — submit the pinned paper config + assert the resulting
  hash equals the committed one (the DASHBOARD_DESIGN §6 guard, as a button).
- **Reconstruction panel at the deployed config** — the SQ-1b curve shown is from one config;
  ideally regenerate at the deployed operating point.

### Paper
- **(blocks paper) §6 headline numbers** — SQ-5 ordering + significance; SQ-1d/SQ-7 results.
- **Reference curation** from `SOTA_SCAN.md`; finalise the novelty ledger; figures (the
  saturation two-line, the reconstruction curve, the per-subgroup strata).
- **Position-paper framing** of §3/§8 — confirm the balance between worked example and the
  general method + commentary (the durable contribution).

### Open decisions needing your / collaborators' input
- Minimal `system_descriptor` that a practitioner can express *and* that is meaningful to an
  assessment?
- Admissible subgroup definitions (without re-identification) and their Solid representation +
  consent?
- For "does this *analysis* pose higher risk to this group?", what is the unit of analysis
  (model / feature set / attack) and how is it declared on the card?
- Reproduction stance: ship local-tutorial + turnkey-AWS as the supported paths, and treat
  local-paper-scale as best-effort? (Recommended.)

## Known issues / tech debt observed

- Flower's `start_simulation` is deprecated and Ray-backed; for 1–5 silo clients a Ray cluster
  is heavy (≈7 s startup *per simulation*) and was the source of the MPS hang. This dominates
  shadow-pool cost: SQ-1a at tutorial scale (12 shadows) took ~108 s, ≈90 s of which is Ray
  startup. At paper scale (128 shadows) that extrapolates to ~20 min/run, which matters for
  the paper-scale campaign and is why the dashboard needs the async/job-queue design.
  Candidate fix: a non-Ray in-process FedAvg path (or Flower's newer simulation API) — would
  cut shadow-pool wall-clock by roughly an order of magnitude. (Tracked; becomes worth doing
  before the full paper-scale run — flagged as new open question O8.)
- `federated_train` reconstructs final parameters by replaying per-round aggregate deltas
  (a noted TODO in the code) rather than reading Flower's final state directly. Works, but
  worth tidying when we touch the strategy for O4.

*Last updated: 2026-06-05.*
