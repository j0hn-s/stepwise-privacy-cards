# The DP mechanism — per-example DP-SGD and why it matters

This specifies the differential-privacy mechanism the harness actually runs, the privacy
unit it guarantees, and how ε is accounted. It exists because the earlier implementation
clipped the *batch-mean* gradient, which is **not** a valid DP mechanism — a mistake worth
recording so the paper states the guarantee correctly (paper §5 / §7; YAPS card
`risk_calibration`).

## 1. What the mechanism is

Each silo (FL client; a hospital/trust) runs local **DP-SGD** [Abadi et al., CCS 2016] for
`client_steps × n_rounds` steps. For each lot (mini-batch) of size `L` sampled from the
silo's `N` records:

1. compute the **per-example** gradient `g_i` for every example `i` in the lot
   (Opacus `GradSampleModule`, `flta_eval/fl.py:_FltaClient.fit`);
2. **clip each `g_i`** to L2 norm `C` (`clip_norm`): `ḡ_i = g_i · min(1, C/‖g_i‖)`;
3. **sum** the clipped per-example gradients: `G = Σ_i ḡ_i`;
4. add **Gaussian noise** `N(0, (σC)²I)` with `σ = noise_multiplier`;
5. divide by the lot size and take the SGD step: `θ ← θ − lr · (G + noise)/L`.

The coordinator then averages silo updates (cross-silo FedAvg).

## 2. Why per-example clipping is the whole point

DP-SGD's guarantee rests on **bounded per-example sensitivity**: clipping each example's
gradient to `C` means adding or removing one example changes the summed gradient `G` by at
most `C` in L2 norm. Gaussian noise calibrated to that sensitivity (`σC`) then gives a
per-step (ε, δ) bound, and composition across steps gives the total.

Clipping the **batch-mean** gradient (the earlier implementation) bounds the norm of the
*aggregate*, not any single example's contribution. One example can still move the mean
gradient arbitrarily before the clip, so there is **no per-example sensitivity bound and no
valid (ε, δ) guarantee** — the RDP/PRV accounting simply does not apply. The reported ε would
have been a number with no operational meaning. This is the single correctness issue that, if
left, would have invalidated the paper's DP claim (CRITIQUE A1). It is now fixed: the
mechanism computes genuine per-example gradients and clips them individually.

## 3. The privacy unit and cross-silo composition

The unit we guarantee is the **record/example**. A patient's records live in exactly one
silo, so only that silo's DP-SGD mechanism touches them; the coordinator's averaging of silo
updates is **post-processing** and cannot weaken the guarantee. Therefore a record's
(ε, δ) is its **silo's local DP-SGD** guarantee — `steps = client_steps × n_rounds` steps at
noise multiplier σ and lot sampling rate `q = L/N_silo`.

We report the **worst silo** (largest ε — the smallest silo, which has the highest sampling
rate) as the headline analytic ε, with the per-silo breakdown
(`RunSpec.analytic_epsilon`, Opacus PRV accountant [Gopi et al., NeurIPS 2021], RDP fallback).
Because device dropout and silo outage (O4) only *reduce* an example's participation, the
full-participation accounting is a conservative upper bound.

This per-example analytic ε is reported **alongside**, not instead of, the empirical
worst-record TPR (resolved O1). The paper's thesis is precisely that the scalar ε — even a
sound one — does not by itself convey per-record attack risk; SQ-5 shows the two orderings
can disagree.

## 4. What is still simplified (honest scope)

- **Unweighted vs sample-weighted aggregation** (CRITIQUE C1) is a separate FedAvg choice,
  tracked in `docs/STATUS_OPEN_QUESTIONS.md`; it changes the global model, not the per-example
  local guarantee above.
- **Heterogeneous clip per silo** (device-profile blending) means silos use different `C`;
  the per-silo accounting uses each silo's own σ and q, which is correct, but the global
  model mixes updates calibrated to different `C` — discussed in the paper.
- We do **not** claim amplification by silo subsampling in the headline ε (silos participate
  every round unless `silo_outage_rate > 0`); the saturation panel's user-level line is the
  literature-expected trend, not this accountant's output (CRITIQUE E1).

*Last updated: 2026-06-04. Update if the mechanism, the privacy unit, or the accountant changes.*
