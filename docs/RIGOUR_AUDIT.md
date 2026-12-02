# Rigour audit — are we implementing what we proposed, at scale, with tests?

An honest self-audit (2026-06-04) in response to the concern that rigour is
slipping. Verdict up front: **scale, the DP mechanism, and SQ-2/3 are solid; but
rigour has genuinely slipped in identifiable places — most importantly the
headline SQ-5 claim is not yet verified at scale, SQ-6 is simulated not real, and
several "it's done" items are not execution-tested.** Details below, with the
plan to close each gap.

## A. What IS as proposed (confirmed)

- **Scale.** 500 patients, 100 partition pods, silos 50/30/20, **T=200 grounded
  empirically** (convergence_probe, not inherited), σ=1.1, δ=1e-5, **128 shadows**
  for SQ-1a. Re-prepared at this scale; SQ-1a actually ran it. ✓
- **DP mechanism (sound).** Genuine **per-example DP-SGD** (Opacus GradSampleModule:
  per-example clip → sum → σC noise → ÷ lot) with the **Opacus PRV accountant
  matched to the mechanism**, reported per silo. This replaced a batch-mean-clip
  version that had no valid guarantee. ✓ (`DP_MECHANISM.md`)
- **Aggregation.** Sample-weighted FedAvg, justified + shadow-parity-consistent. ✓
- **SQ-2 / SQ-3 (rigorous, ground-truth-checked).** 500/500 pod firing-set match,
  0 false inclusions/exclusions; 16/16 battery chains, all COMP rules TPR=TNR=1.0
  against *independently hand-authored* expectations. ✓
- **SQ-1a (at scale).** 128-shadow LiRA, worst-record TPR + bootstrap CI,
  audit-trailed with real commit + config hash. ✓
- **Evidence honesty (Naman).** Evidence-class limits machine-readable; RISKCAL-004
  flags insufficient evidence for the threat profile. ✓
- **Tests present.** `make integration` 7/7 (100-pod data); evidence pytest;
  TEE attestation 8/8; dashboard backend 13/13 incl. a config-hash single-source
  guard. ✓

## B. Where rigour HAS slipped (gaps — being honest)

1. **[CRITICAL] SQ-5 — the headline claim — is not yet verified at scale or
   multi-seed.** The paper hinges on scalar-ε ordering disagreeing with empirical
   worst-record ordering. At *tutorial* scale the orderings differed but the run
   self-reported **"NOT statistically supported"** (CIs overlap). We have **not**
   yet produced a statistically-supported disagreement at paper scale across
   seeds. Until we do, the central contribution is unproven.
   → **Close:** run `sq5 --paper-scale` + multi-seed (≥5 seeds), require disjoint
   CIs on the swapped configs (`assess_orderings`), report stability across seeds.

2. **SQ-6 real-attestation path now built + wired; remaining gap is host execution.**
   The full server is in place: in-enclave vsock aggregation + NSM attestation
   (`flta_eval/tee/nitro.py`), the real CBOR/COSE document verifier
   (`verify_attestation.verify_nitro_document`: AWS cert-chain → ES384 COSE sig →
   pinned PCR0 → `user_data`==aggregate hash), the enclave image entrypoint
   (`aggregate.dockerfile`), and the SQ-6 runner's `nitro` branch (ships per-round
   per-silo deltas to the enclave, verifies the document, fails closed). sim/mock
   remain honestly labelled as plumbing, not a hardware root of trust.
   → **Close (remaining):** run on the Nitro host per TEE_RUNBOOK §7 (operator step:
   `aws configure` → `make tee-up APPLY=1` → build `.eif` + pin PCR0 →
   `FLTA_ENCLAVE_CID=… run_sq.py sq6 --tee-mode nitro`). vsock + NSM cannot be
   exercised off-Nitro, so this is the one item that genuinely needs the operator.

3. **SQ-7: ε now arm-specific (fixed); paper-scale run still pending.**
   `analytic_epsilon` now computes each silo's ε from its blended device-profile
   config (per-silo DP-SGD steps = client_steps×T and lot rate = batch/records),
   so the worst-silo ε tracks the device mix — e.g. hospital-heavy ε≈2.84 vs
   wearable-heavy ε≈0.33 (fewer local steps, smaller lots). Guarded by
   `apply_device_profiles`, so SQ-1/SQ-5 are unchanged (verified). This also gives
   SQ-7 its own instance of the thesis: ε ranks wearable-heavy as "more private",
   which the empirical worst-record TPR need not corroborate.
   → **Close (remaining):** run `sq7 --paper-scale` (serially, after SQ-5).

4. **SQ-1c canary audit is non-binding (ε_lower = 0 even at 200 canaries).** At
   σ=1.1 the one-run audit detects ~0 canaries, so it produces no useful empirical
   lower bound. This is honest (DP works) but it is a **limitation, not a result**
   — we must present it as "the audit does not bind at this σ", not as evidence.
   → **Close:** state as a limitation; optionally sweep σ to find where it binds.

5. **Notebooks ported but NOT execution-tested.** sq1/01, sq5/01, 03_canary were
   ported onto the runners but `make eval` has not been run end-to-end, so they are
   structurally correct but unverified by execution.
   → **Close:** run `make eval` once (serially) and confirm clean execution.

6. **The "bit-for-bit" verification claim is only partially tested.** The
   single-source-of-truth test asserts *config-hash* equality between dashboard and
   a direct runner, not full *result-record* equality (modulo timestamp) that
   DASHBOARD_DESIGN §6 claims.
   → **Close:** add a test that runs one SQ via the route and via the runner and
   asserts record equality modulo timestamp.

7. **Empirical reproducibility not verified at the result level.** We verified
   seed/participation determinism + config hashing, not that two independent runs
   yield identical worst-record TPR. The audit-trail implies byte-reproducibility.
   → **Close:** run one SQ twice at fixed seed; assert identical headline metric.

8. **Worst-record CI is wide** (SQ-1a [0.05, 0.31]) — the max-over-60-targets is
   high-variance; multi-seed is needed for a confident headline number.
   → **Close:** fold into the multi-seed campaign.

## B′. Infrastructure reliability (newly fixed, 2026-06-04)

The recurring "SQ-1a/SQ-1d stuck at ~0.1 %% CPU for hours" failures were **not**
caused by running Ray jobs concurrently (the earlier working theory). Root cause:
the venv has minimal `ray`, not `ray[default]`, so Ray's per-node dashboard/metrics
agent fails to import `aiohttp`/`opencensus`, loads zero modules, and never signals
ready — `gcs_server` then blocks ~30 s in `MetricsAgentClient.WaitForServerReadyWithRetry`
and wedges actor scheduling, so every `start_simulation` hangs in its first round.
The full fix is three changes in `flta_eval/fl.py`, all needed for a reliable
*unattended* paper-scale campaign: (1) `ray_init_args={"include_dashboard": False, …}`
removes the metrics-agent dependency; (2) a SIGALRM **watchdog** around
`start_simulation` (`_run_simulation_resilient`, `FLTA_SIM_TIMEOUT` default 360 s)
force-restarts and retries any sim stalled at 0 % CPU — an intermittent startup
stall still hit ~1 sim in ~290 otherwise; (3) a `num_cpus=4` cap with Flower's
default clean per-sim Ray — the ~22 h/seed slowdown (load avg ~17) was Ray
autodetecting 12 CPUs and spawning/killing 12 workers per sim ~1000×; capping the
cluster (sims use ≤3 clients) makes each fresh `ray.init` cheap and gives a
**constant ~52 s/sim** (proven flat over 12 sims → ~5.6 h/seed). NB reusing one Ray
session (`keep_initialised=True`) instead *degrades* — the object store bloats and
spills — so clean per-sim teardown is the right choice. Verified: `integration_check`
8/8 including a new
**bit-for-bit reproducibility** check (same config → identical FL result, which
also makes the watchdog's deterministic-retry safe); the watchdog unit-tested to
fire on a hang and recover. **Why this matters for rigour:** the multi-hour
paper-scale campaigns (SQ-5 multi-seed, SQ-1d, SQ-7) are now reliable and
self-healing rather than silently hanging or thrashing — which is what had been
blocking the headline runs.

## C. Priority to close (in order)

1. SQ-5 paper-scale + multi-seed with significance (the headline). **In progress:**
   single-seed paper-scale run launched to measure unit cost + test whether the
   disagreement is statistically supported at scale; `scripts/multi_seed_sq5.py`
   rewritten as a thin wrapper over the canonical runner (was a divergent
   flat-100-pod / T=15 / RDP implementation — now removed).
2. Real Nitro attestation server (SQ-6) — **server + verifier + runner `nitro`
   branch built and wired** (gap B2); remaining is host execution (operator).
3. SQ-7 paper-scale + per-silo ε.
4. `make eval` end-to-end + result-equality + reproducibility tests.
5. Frame SQ-1c honestly as non-binding.

*Last updated: 2026-06-04. Update as gaps close.*
