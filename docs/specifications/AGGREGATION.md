# Cross-silo aggregation — sample-weighted FedAvg

Specifies how the coordinator combines silo updates, why we weight by example
count, and — importantly — how that choice is consistent with the privacy
attacks and DP accounting we run. Feeds the paper's method section; the earlier
unweighted mean was an unjustified default (CRITIQUE C1).

## Decision

The coordinator uses **sample-weighted FedAvg** [McMahan et al., AISTATS 2017]:
the global update is `Σ_k (n_k / Σ_j n_j) · Δ_k`, where `Δ_k` is silo `k`'s model
delta and `n_k` its number of **contributing** examples this round (post-dropout).
Implemented in `flta_eval/fl.py:_RecordingFedAvg.aggregate_fit`.

## Why weighted, not uniform

FedAvg's global objective is the population-weighted average of the silos' local
objectives; weighting by `n_k` is the estimator that targets it. With deliberately
unequal silos (the pinned 50/30/20 patient split) a uniform mean optimises a
*different* objective — it treats a 20-patient district trust as equal to a
50-patient teaching hospital — which is neither standard nor what a medical-CPS
deployment intends. Using the **post-dropout** count means device dropout (O4)
correctly reduces a silo's round influence rather than silently re-weighting.

A uniform alternative is sometimes used in DP-FL to *bound any single client's
influence* for **user/client-level** DP. That is not our setting: our DP unit is
the **record/example**, accounted locally per silo (see `DP_MECHANISM.md`), so
bounding silo influence is not required for the guarantee, and sample-weighting
is the consistent, standard choice. We state this trade-off explicitly rather
than leaving the weighting implicit.

## Alignment with the privacy attacks and evaluation (SOTA)

This is the part a reviewer will check — the aggregation must not quietly
invalidate the attack methodology.

- **Shadow-target parity (LiRA / RMIA).** Carlini et al. (IEEE S&P 2022) and
  Zarifzadeh et al. (ICML 2024) require each shadow model to be trained by the
  *same* procedure as the released ("target") model, so the per-target reference
  distributions are calibrated. Our shadows go through the *same* `federated_train`
  and therefore inherit weighted aggregation automatically — parity is preserved.
  A mismatch (weighted target vs unweighted shadows) would bias the membership
  test; consistency here is a correctness requirement, not a nicety.
- **DP accounting.** Weighting is applied to the already-clipped, already-noised
  silo updates, i.e. it is **post-processing** of each silo's local DP-SGD output.
  Post-processing cannot increase privacy loss, so the per-example (ε, δ) from the
  PRV accountant is unchanged by the weighting. Weighting consumes no budget.
- **Threat model.** The honest-but-curious coordinator (primary profile) computes
  the weighted mean from silo sizes, which are non-sensitive metadata. Under the
  malicious-client profile (SQ-8) a compromised silo could *inflate its reported
  `n_k`* to gain weight — the standard FedAvg weight-poisoning concern. Robust /
  secure aggregation (Krum [Blanchard et al. 2017]; RFA [Pillutla et al. 2022];
  SecAgg) would mitigate it; we name this as out of scope (SPEC_GAPS Byzantine)
  and flag that the weighted mean is only sound under the honest-coordinator
  profile. This ties the aggregation choice directly to the threat-profile framing
  the card already carries.
- **Saturation / minority effect.** Sample-weighting gives small silos — and the
  minority records within them — *less* representation in the global model, which
  is coherent with the non-monotonic worst-record story (Sun et al. 2025 minority
  effect; Hu et al. 2024 non-monotonicity in client count; `SATURATION_SCAN.md`):
  fragmenting a population into more, smaller silos can raise worst-record risk for
  minorities even as average risk falls. The aggregation rule and the saturation
  narrative are therefore consistent, not in tension.

## Reproducibility

Aggregation order is canonical (silos sorted by partition-id), the weighted
average is exact, and the choice is part of the mechanism the config hash pins.
Switching back to uniform would be a different mechanism and a different hash.

*Last updated: 2026-06-04.*
