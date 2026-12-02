# Implementation critique — what an expert would challenge

A standing, honest record of how a domain expert would attack this implementation, written
so the paper's limitations section (C5) is grounded in real engineering facts rather than
hand-waving, and so we do not over-claim. Each item: the criticism, why it matters, current
status in the code, and our response (fix now / reframe / paper limitation / future work).

This complements `docs/specifications/SPEC_GAPS.md` (scope/scale gaps) and
`flta_eval/evidence/limits.py` (evidence honesty). It feeds paper §7 and the YAPS card's
`risk_calibration` honesty: the card reports three ε quantities and an empirical
`measured_advantage` *because* no single number here is a sound privacy guarantee on its own.

Severity: **[H]** undermines a formal claim if unaddressed; **[M]** weakens a result;
**[L]** presentational / reproducibility.

---

## A. DP / Opacus reviewer

> **A1 & A2 — RESOLVED (2026-06-04).** The mechanism is now genuine per-example DP-SGD
> (Opacus `GradSampleModule`; per-example clip → sum → `σC` Gaussian noise → ÷ lot size in
> `flta_eval/fl.py:_FltaClient.fit`), and ε is computed by the Opacus PRV accountant matched
> to that mechanism, per silo (`RunSpec.analytic_epsilon`). See
> `docs/specifications/DP_MECHANISM.md`. The original critique is kept below for the record.

### A1 [H] The local update is not per-example DP-SGD, so the ε is not a sound guarantee
`flta_eval/fl.py:_FltaClient.fit` clips the **mini-batch mean gradient** to `clip_norm` and
then adds Gaussian noise. Abadi et al. (CCS 2016) DP-SGD requires clipping **per-example**
gradients (bounding each example's L2 sensitivity to `C`) before summing and adding noise
`σC`. Clipping the aggregate gradient does not bound a single example's contribution, so the
standard per-example RDP/PRV accounting does not apply to this mechanism.
- **Why it matters:** any ε we print is not a formally valid (ε, δ) bound for this code.
- **Status:** hand-rolled clip-then-noise on the batch mean; no per-example gradients.
- **Response (decision needed):** either (i) implement genuine per-example DP-SGD (Opacus
  `GradSampleModule` / `DPOptimizer`, or functorch per-sample grads) so the accounting is
  sound, or (ii) stop reporting ε as a guarantee and lean entirely on the empirical
  measurement (consistent with the paper's thesis), labelling the analytic number a
  heuristic envelope only. We must not claim "Opacus PRV accountant" (card/LIBRARIES) while
  the released-model mechanism never passes through Opacus. **Tracked as the top open item.**

### A2 [H] The analytic ε does not match the mechanism
`RunSpec.analytic_epsilon` calls `fl.rdp_epsilon` with `sample_rate=1.0` and ignores
`client_steps` (local steps per round), the FedAvg averaging, and per-silo heterogeneous
`clip_norm`. It is a single-α RDP envelope, not the PRV accountant, and assumes a
subsampling structure the run does not have (all silos participate every round).
- **Why it matters:** the "scalar ε" axis in SQ-5 is only as meaningful as this number.
- **Response:** report it explicitly as a *loose envelope* (already labelled in the record's
  `analytic_epsilon.note`), and — if we keep a formal ε at all — compute it with a real
  accountant matched to the actual sampling/clipping. Cross-reference A1.

### A3 [M] DP unit vs privacy unit
We account at the silo level but the unit of concern is the patient/record. A silo-level ε
says little about per-patient privacy unless we argue group privacy, which we cannot while
A1 holds. We already resolved (O1) to report both and headline the empirical per-record
measurement; this critique is why that decision is the honest one.

---

## B. Membership-inference / LiRA reviewer

### B1 [H] "Per-record" MIA over silo-pooled clients conflates record- and silo-membership
In `attacks.per_record_mia_pool`, a target's IN/OUT split is `pod_id in shadow.pod_ids`,
where `pod_id` is now the **silo** index. Every record in a silo shares the same IN/OUT label
across shadows. So the attack measures whether a record's **silo** was in training, not
whether the **record** was — closer to a source/silo-membership attack (Suri 2023; Tong
2024) than Carlini per-record MIA.
- **Why it matters:** the headline "worst-record TPR" is really "worst-record-given-silo-
  membership"; calling it per-record memorisation is misleading.
- **Response:** rename/reframe honestly (silo-conditioned per-record MIA), and/or add a true
  leave-one-record-out variant within a fixed silo set for a subset of targets (expensive).
  At minimum the paper must state the membership granularity precisely. This is a genuine
  consequence of the "silo = client, pooled patients" topology decision.

### B2 [M] FPR=1e-3 is parametric, not empirical, and under-resolved at our scale
The TPR at FPR=1e-3 comes from a per-target Gaussian fit (LiRA closed form), not an empirical
count — we cannot resolve 1e-3 with tens of targets and tens of shadows. With `n_shadow` in
the single/low double digits, the per-target IN/OUT Gaussians are estimated from very few
samples, so the worst-record statistic is high-variance (this is exactly why the tutorial-
scale TPRs are ~0.7–0.84 and unstable).
- **Response:** paper-scale runs must use the SOTA shadow budget (≥128, ideally Carlini-scale
  256) and report bootstrap CIs; tutorial-scale numbers are illustrative only and must be
  labelled as such everywhere.

### B3 [M] "Worst-record" = max over targets is order-statistic-biased
The maximum grows with `n_targets`; comparing worst-record across configs with different
effective target pools is unfair. Consider a fixed high quantile (e.g. 99th percentile) or
report worst-record at matched `n_targets` with CIs.

---

## C. Flower / FL-systems reviewer

### C1 [M] Aggregation is an unweighted mean of deltas, not sample-weighted FedAvg
`_RecordingFedAvg.aggregate_fit` does `np.mean` over silo deltas. Standard FedAvg weights by
each client's example count. With deliberately unequal silos (50/30/20) and per-round device
dropout changing example counts, unweighted averaging over-weights small silos and changes
both utility and the privacy story.
- **Response:** switch to sample-weighted aggregation (and decide how dropout-reduced counts
  weight), or justify the unweighted choice explicitly. Affects every SQ — change before
  paper-scale.

### C2 [M] The released model is reconstructed by replaying deltas; the chain hashes the delta
`federated_train` rebuilds final params by summing per-round `aggregate_grad` onto the init
(a noted TODO), rather than reading Flower's final parameters; `runners/chain.py` hashes
`aggregate_grad` (a per-round **delta**) under the field name `model_sha256`. So the artefact
that is attacked (reconstructed model) and the artefact that is attested (per-round deltas)
are produced by different paths, and the field name overstates what is committed.
- **Response:** read the final parameters directly from the strategy, hash the actual model
  state per round, and rename the committed quantity accurately.

### C3 [L] `start_simulation` is deprecated and Ray-backed
Reproducibility is tied to a deprecated API; Ray adds ~7s/run and was the source of the MPS
hang. Migrate to the current Flower simulation API; pin versions. (We chose fidelity over
speed for O8, so we keep full shadow pools — but the deprecation is still debt.)

### C4 [L] Determinism is asserted at the participation level, not bit-for-bit on weights
We verified participation patterns and config hashes reproduce; we have not asserted the
trained weights are bitwise identical across runs (PyTorch/Ray ordering). Claim only what we
test.

---

## D. Solid / decentralised-identity reviewer

### D1 [M] The FL path does not enforce consent or read from real pods
The simulation trains on the static partition; consent/withdrawal is checked by the rule
engine on metadata, but withdrawing consent does not remove a patient's data from the next
training round, and the in-process simulation does not read pods over HTTP. Cross-IdP
federation is simulated (already in SPEC_GAPS G-SOLID).
- **Response:** state plainly that consent enforcement is a metadata-layer check, not a
  training-time data gate, in this submission; name training-time consent gating as future
  work.

### D2 [M] The hash chain commits to silos, not to the consenting subjects
`runners/chain.py` records synthetic silo participant ids, not the patient WebIDs/consent
receipts backing each round. The chain attests "silo X participated" but not which consents
authorised it — weakening the accountability story (and compounding Naman's point, already in
`flta_eval/evidence/limits.py`).
- **Response:** commit a hash of the participating consent-receipt set per round; keep the
  honest limits framing.

---

## E. Cross-silo DP-FL theory reviewer

### E1 [M] The user-level amplification story needs subsampling we do not account for
The dashboard saturation panel plots a downward "user-level ε amplification" line, but with
all silos participating every round (`sample_rate=1.0`) there is no subsampling amplification.
Amplification only arises under random participation (which `silo_outage_rate>0` introduces) —
and we do not currently fold that into any ε. The amplification curve and the ε computation
are disconnected.
- **Response:** either drive the amplification line from an accountant that models the actual
  per-round participation, or present it purely as the literature-expected trend with the
  empirical per-record line as the measured counterpoint (per SATURATION_SCAN.md), never
  implying the two share a mechanism.

---

## Priinciples for the SQ-5 validation (direct response to the "don't agree/disagree for the
## sake of it" concern)

A claimed ordering (agreement *or* disagreement) is only reported as **robust** when the
worst-record TPR confidence intervals of the configs that change rank do not overlap, and
(at paper scale) the ordering is stable across seeds. At tutorial scale the SQ-5 record is
explicitly marked illustrative and `ordering_robust: false` whenever CIs overlap — so we
never hang the C4 claim on noise. See `flta_eval/runners/sq5_scalar.py`.

*Last updated: 2026-06-04.*
