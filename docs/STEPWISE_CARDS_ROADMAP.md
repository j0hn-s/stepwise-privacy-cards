# Stepwise-Privacy-Cards build list — post framework / position-paper

What needs to be built out in *this* repository once the privacy-explorer catalogue work and the beyond-scalar-epsilon position paper are settled. Scoped to items that stem from this round of work specifically — the position paper's Section 4 worked-example commitments, and the legacy-vs-PET (SDC) thread. This is paper-2 (adversarial-methods) scope throughout: nothing here should block or feature in the position paper, which stays illustrative and keeps its `[proposed]` tags regardless of how much of this list lands.

**Relationship to existing tracking docs** — this list is new and additive, not a replacement:
- [`docs/STATUS_OPEN_QUESTIONS.md`](STATUS_OPEN_QUESTIONS.md) tracks the CPSIoTSec 2026 paper's own increment history and open items (dashboard polish, §6 headline numbers, subgroup-card work). Different paper, different scope — cross-referenced below where relevant, not duplicated.
- [`docs/specifications/SPEC_GAPS.md`](specifications/SPEC_GAPS.md) tracks known limitations honestly (G-SCALE-*, G-EVID-*, G-THREAT-*, G-ATTACK-*, G-SOLID-*). Several items below are new instances of those same gap categories, not new categories.
- [`docs/PRIVACY_EXPLORER_MAP.md`](PRIVACY_EXPLORER_MAP.md) is the reuse/extension map against privacy-explorer. It's currently stale (references the deleted `fl_torch.py`, yaps schema 1.2 not 2.0, and doesn't mention `runners/`, `tee/`, `evidence/`, `silos.py`, `device_heterogeneity.py`, `aws_compute.py` at all) — a refresh pass is listed as housekeeping below, independent of the rest of this list.

Architecture note grounding everything below: this repo already has a mature `runners/` SQ-plugin registry (`register("sqN")` in `flta_eval/runners/registry.py`), a real evidence-class hierarchy (`flta_eval/evidence/limits.py`) with working Ed25519-signed consent receipts and a coordinator hash-chain (not mocked), and real AWS Nitro TEE attestation code (`flta_eval/tee/`). New work below should extend these, not duplicate them.

---

## 1. SDC + TRE — AI-healthcare disclosure-control instance (P-09 pattern)

The most fully-scoped item — the plan from the previous round, refined against the actual current architecture.

- **Card**: a schema-2.0 card built from the *existing* trained BloodMNIST FL classifier — a subgroup-calibration table (predicted vs. observed, broken down by simulated pod/demographic attributes), SDC-protected. Reuses the 500-patient/pod infrastructure rather than inventing an unrelated clinical model.
- **Rules**: port `SDC-001`–`SDC-006` from privacy-explorer's `yaps/rules/rules.yaml` into `flta_eval/rules.py` as native Python functions, matching the existing `COMP-*` style.
- **Attacks — new `sqN` runner** (e.g. `sq9_sdc_disclosure.py`, registered via the existing `registry.py` pattern):
  - `subtraction_recovery_attack` — margin-subtraction recovery of a suppressed cell across two releases sharing margins. Tests `SDC-002` for real, not just as a documentation check.
  - `motivated_intruder_singling_out` — auxiliary-attribute singling-out against the released table. Tests `SDC-003`.
  - `model_assisted_cell_narrowing` — **the headline result**: uses black-box access to the already-trained model plus the released table to narrow which cell a target record falls in. This is the empirical answer to `SDC-005`'s open question (do classical thresholds, calibrated for raw tabulations, hold once the table is model-derived) — a number, not a caveat.
- **Evidence**: wire new SDC artefact types (frequency-rule threshold, suppression pattern) into the *existing* evidence-class hierarchy (`evidence/limits.py`) rather than inventing a parallel reporting block for SDC. This is also the first real test of whether that hierarchy generalises past DP-shaped claims.

## 2. S-03 (FL + MPC + DP-C) — secure-aggregation variant of the anchor

- A secure-aggregation layer (mock secret-sharing sum is fine and consistent with this repo's own honest sim/mock labelling convention, already used for TEE per `SPEC_GAPS.md` G-THREAT-2) added to the existing FL path.
- New rule: the *closed* counterpart to `COMP-SECAGG-001` — currently that rule only fires AMBER for the *absence* of secure aggregation; once S-03 lands there should be a positive check confirming it actually closes the gap.
- **Attack, directly comparable to existing results**: does secure aggregation measurably close the per-record MIA gap that S-01's own `residual_risk` field already documents? Re-run `per_record_mia_pool` under S-03 and compare against the existing S-01 numbers — cheap, because the attack machinery already exists; only the aggregation layer is new.

## 3. S-02 (TRE + TEE + DP-C) + federated-multi-SDE extension — governed-access instance

The biggest architectural lift on this list, flagged as such.

- Not federated-learning-shaped, so it can't reuse `fl.py` directly. Needs an output-checking simulation: a minimum-cell/output-clearance gate wrapping a query interface, closer to a TRE mock than an FL run.
- **Multi-SDE extension** (from the position paper's TRE bullet): simulate 2+ SDEs, each with independently declared governance rules that can disagree on which stack is authorised. `silos.py`'s existing multi-institution topology is a reasonable base to extend rather than a fresh build. This is a genuinely new governance-conflict scenario — the first place a disagreement between sites' authorised stacks becomes a first-class, representable outcome rather than an assumption.

## 4. P-06 (TEE + ZKP) — verifiable-inference instance

Explicitly the lowest priority here — the catalogue itself marks P-06 `confidence: theoretical`, so a toy demonstration is the right scope, not production ZKP engineering.

- Nothing in this repo touches ZKP yet. A small circuit proving a model's prediction was computed correctly without revealing weights is enough to make the card real and exercise the rule engine's `CPSDEV`/assurance checks against a genuinely different exposure problem (EP-07, verifiability — not disclosure).

## 5. Synthetic-data instances (DP-generative vs. rule-based vs. real-data baseline)

- A DP-trained generator and a rule-based synthesiser, each its own card, each compared against the real-data (S-01) baseline. Unlike items 1–4, this one can reuse the existing per-record MIA harness (`per_record_mia_pool`) directly against each generator's output — the attack machinery transfers here where it doesn't for SDC or ZKP.

## 6. Cross-cutting: make the Solid governance-decision gate real

Arguably the most important item on this list — it's the one claim in the position paper's Figure 1 that isn't yet demonstrated as running code.

- **Verified against current code, not memory**: `ConsentReceipt.scope` is defined and stored (`flta_eval/evidence/consent.py:50,60,73`) but is not read by any rule in `flta_eval/rules.py` — grepped directly, confirmed absent. Today's consent mechanism is a lifecycle/validity gate (present, unexpired), not yet a constraint checked against a card's declared architecture.
- **Build**: a rule (or pre-flight check ahead of a run) that reads `scope`, compares it against the card's declared `pet_components`/parameters, and blocks or flags a mismatch — turning the existing signed-record infrastructure into the operational gate the paper describes, rather than adding new cryptography. The hash-chain and Ed25519 signing already needed for this are real and working; this item is about *reading* `scope`, not building new evidence machinery.
- Version-stamping (a revised governance decision shouldn't retroactively invalidate a prior run's reproducibility) needs a decision on where the version lives — likely a field alongside `scope` in the consent receipt, checked at evaluation time. Worth a design pass before coding.

## 7. Harness generalisation beyond gradient-based training

The position paper's own "where contribution would help" ask (Section 5). Given `PRIVACY_EXPLORER_MAP.md`'s existing stated boundary ("FLTA is a separate target" from the aggregate-query attack surface in `privacy-eval/`), this should mean making *this repo's own* runner/rule/evidence architecture generic enough to host a non-gradient computation — not pulling in privacy-eval's OXFORDIA harness. Item 1 (the SDC subgroup-calibration table) is the first real test of that generality: if the `runners/` registry and evidence hierarchy can host a table-disclosure SQ cleanly, the generalisation claim is substantiated; if it can't, that's the actual finding.

## 8. OXFORDIA-shaped instances — MPC and DP trialled *separately*, across pods, for a *statistic* rather than a model

Added 2026-09-10, prompted by the Oxford collaborator's email on OXFORDIA's own open research questions, revised 2026-09-17 after clarifying the email's actual ask: OXFORDIA wants to trial MPC and DP as **two independent** extensions to what their plugin system supports, not necessarily combined into one architecture. Distinct from every other item on this list: items 1–5 are all federated-learning-shaped (a model is trained, gradients/updates are the disclosure surface). OXFORDIA's actual architecture is federated-**analytics**-shaped — several independently-governed Solid pods jointly computing a statistic (mean, count, survival curve) without pooling raw data, with no model training step at all. This repo has no instance of that computation shape yet, and neither does the FL-centric part of the catalogue. Two separate tracks, not one combined card:

- **Track A — MPC alone**: secure multi-party computation of a joint statistic across 2+ simulated pods, no DP layer. Reuse the pod federation infrastructure in `flta_eval/pods.py`/`silos.py`, but replace the FL training loop with a secure-sum computation. `S-03`'s secure-aggregation layer (item 2) may be directly reusable even though the surrounding computation is different in kind. **Attack**: does MPC-across-pods actually scale past a handful of sites, and does the released statistic hold up under a reconstruction-style attack (Dinur–Nissim-adjacent, not MIA — the right attack family for an aggregate-release surface, per the same distinction already made for the SDC card's attacks)?
- **Track B — DP alone**: central DP applied to more computation shapes than the mean query the position paper already covers (count, proportion, a regression coefficient) — extending, not duplicating, the existing DP-C-mean / Kaplan–Meier-open-gap worked example. `Opacus` (already in the harness) is built for gradient-based training, not this; `OpenDP` (see privacy-explorer's `TOOLING.md`) is the better-fitted library for this track specifically.
- These two tracks are deliberately *not* merged into a combined-MPC+DP card — privacy-explorer's T5 registry (`data/exclusions.yaml`) already excludes a standalone combined MPC+DP pairing (`E-02`) for lack of a non-FL assurance narrative, and OXFORDIA's own ask, read correctly, doesn't call for combining them either. `E-02` stays excluded; no action needed there.

**Framing worth keeping explicit going forward**: OXFORDIA's email states they want to "stay ahead of the development work... so that when we have funding to hire developer, they can quickly follow our instructions and deliver a deployable product rather than spending time in finding solutions to the unresolved challenges." That is precisely what a stepwise-privacy-cards instance is *for* — declare a candidate architecture, attack it, get real scalability/privacy numbers, before anyone writes production code. Items 1 and 8 on this list are the two clearest opportunities to do that concretely for OXFORDIA specifically, once resourced.

**NIST Genomics PPFL Testbed positioning note**: the testbed already cited in the position paper (federated learning + DP, genomics, with its own red-team MIA evaluation) is a strong precedent for items 1–5 above — it validates the FL-training-shaped half of this project's approach. It does **not** cover item 8's computation shape (federated analytics/statistics via MPC or HE, no model training) — that gap is open on both sides (neither NIST's testbed nor OXFORDIA's own prototypes have resolved it). Worth stating plainly in any future write-up: this project's federated-analytics work, if built, sits in territory NIST's own testbed doesn't reach either — not just OXFORDIA's.

---

## Out of scope — lives elsewhere, not duplicated here

The aggregate-statistics (mean) + Kaplan–Meier open-gap cards from the position paper's Section 4 bullet belong to `privacy-explorer/privacy-eval/OXFORDIA-node`, which already has real NHANES-based attack code (mean/count MIA, Dinur–Nissim reconstruction, KM singling-out). Per this repo's own stated boundary in `PRIVACY_EXPLORER_MAP.md`, that harness is a separate target from FLTA — don't rebuild it here.

---

## Suggested order

1. **Item 6** (governance gate) — cheapest to scope, and it's the position paper's own central technical claim.
2. **Item 1** (SDC) — fully planned already, self-contained, and doubles as the test of item 7's generalisation claim.
3. **Item 2** (S-03) — cheapest architecturally; reuses `fl.py` and the existing MIA harness directly.
4. **Item 8** (OXFORDIA-shaped MPC-alone / DP-alone statistic tracks) — external-stakeholder relevance is high, but Track A is architecturally the least reused (no existing training loop to adapt); sequence after item 2 so its secure-aggregation layer is already in hand. Track B (DP-alone) is cheaper and can start independently, in parallel.
5. **Items 3, 5, 4** roughly in that order — S-02/multi-SDE is the biggest lift, synthetic-data is medium, P-06/ZKP is explicitly lowest priority.

Nothing here is structurally blocked on anything else; the order above is about cost and payoff, not dependency.

---

## Housekeeping (noted, not part of the build list above)

`docs/PRIVACY_EXPLORER_MAP.md` needs a refresh independent of this work: it still references the deleted `fl_torch.py` "Tier B" path and yaps schema 1.2, and has no mention of `runners/`, `tee/`, `evidence/`, `silos.py`, `device_heterogeneity.py`, or `aws_compute.py`.
