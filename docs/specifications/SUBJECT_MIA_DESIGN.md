# Subject-MIA — design and representation decision

A specification for how subject-level membership-inference results are produced, where they live, and how the rule engine reads them. This document settles the design question raised as Q9 in the rework plan: should subject-MIA share the card's `risk_calibration.measured_advantage` field with per-record MIA, sit in a parallel block, or live in the result records and be summarised in body prose?

The decision: **subject-MIA lives in the result records and is summarised in the paper's body prose; the card's `measured_advantage` holds per-record MIA only.**

This document explains the reasoning, names the alternatives we rejected, and grounds the decision in literature.

## 1. The two attacks answer different operational questions

Per-record MIA and subject-level MIA are not interchangeable. They answer different questions about a deployment, and a privacy card that treats them as fungible is misleading.

- **Per-record MIA** [Carlini et al., IEEE S&P 2022, §3] asks: *given a candidate record, was this exact record in the training set?* The unit of disclosure is the record. The metric is worst-record TPR at a low FPR (often $10^{-3}$). Operationally, this is the right question for record-level governance: a deletion request under GDPR Art. 17, a per-record disclosure-controlled release, a research-use agreement where the unit of authorised use is the record.
- **Subject-MIA** [Suri et al., PoPETs 2023, §3] asks: *given a candidate subject (who may contribute many records), was this subject's data in the training set?* The unit of disclosure is the subject. The metric is worst-subject TPR at a low FPR (with FPR computed over the subject population, not the record population). Operationally, this is the right question for subject-level governance: a patient withdrawal that should retroactively erase every record they contributed, a cross-silo federation where a subject's data may span multiple sites, a research deployment subject to subject-level consent.

A single card field that conflated these would be carrying two operationally distinct claims under one label. That is the kind of conflation Boenisch et al. (EuroS&P 2023, §5) and Carlini et al. (2022, §6) flag as the most common over-reading of FL privacy claims: combining results calibrated against different threat boundaries (or different units of disclosure) loses exactly the structure that makes the calibration useful.

## 2. The decision and what flows from it

The card's `risk_calibration.measured_advantage` block holds **one** principal attack result: the per-record LiRA result that the deployment's `design_target.attack_target` is calibrated against (`attack: "MIA-per-record"`, `target_advantage: 0.030`, `target_fpr: 0.001`). RISKCAL-002 fires when this single result exceeds the target.

Subject-MIA results are:

- **Computed in parallel** by the same attack harness (`flta_eval/attacks.py`), with results written to `results/sq1_subject/`. The audit-trail discipline is identical to per-record MIA — config-hash + seed + dataset-hash + harness-commit + timestamp.
- **Listed on the card** as a `required_artefact` under `assurance_targets.required_artefacts` (the artefact name is "Subject-MIA calibration (SQ-1d)"), pointing to the result-record file with `evidence_class: "reproducible-record"`. This makes the result discoverable from the card without giving it equal calibration-target status.
- **Summarised in body prose** in the paper's §6.1' (one subsection inside the per-record MIA section), reporting worst-subject TPR at FPR = $10^{-3}$, bootstrap CI, and per-class stratification. The card reader's eye is pointed at it; the card's calibration shape is not contorted to hold two principal targets.

The rule engine reads only `measured_advantage` for RISKCAL-002. A future RISKCAL-SUBJECT-002 rule could be added that reads the subject-MIA result record by file convention if a future card wants subject-level calibration to be the deployment's headline claim — that is a different governance shape and the schema 2.0 design intentionally leaves room for it without committing to it.

## 3. Alternatives we considered and rejected

### Alternative A: `measured_advantage` becomes an array of attack results

We considered allowing `measured_advantage` to be either an object (one attack) or an array of objects (multiple attacks). The schema change is small; the engine change is medium. The decision against is on governance grounds, not technical ones: a card's calibration block is a *commitment* — one number against one target, fired by one rule, read by one reviewer. Making the field plural undermines the "one calibration target per card" governance shape that makes the artefact legible. Cards proliferating attack results in `measured_advantage` would converge on the model-cards-as-dumping-grounds anti-pattern [Mitchell et al. FAccT 2019, §4 footnote 2 — the empirical observation that model cards tend to accumulate optional fields until they stop functioning as a governance object].

### Alternative B: subject-MIA gets a parallel block at the top level of `risk_calibration`

We considered adding a `risk_calibration.measured_advantage_by_subject` block at the top level. This avoids the array problem but introduces a different one: the schema then carries two equally-statused calibration paths, and any future attack class (a third one) would demand a third path. The schema becomes a list of attack-specific blocks rather than a coherent calibration shape. This is the wrong direction.

### Alternative C: subject-MIA goes in the body of the paper only, not in the result records

This is the lightest option but loses the audit-trail property: a reviewer cannot verify the subject-MIA number without contacting the authors. Rejected because the audit-trail discipline is the principal reproducibility claim of the artefact paper.

## 4. Why this matches the literature's posture

The literature on subject-level MIA is explicit that the result is *complementary* to per-record MIA, not a replacement for it. Suri et al. (PoPETs 2023, §3) introduce the attack precisely because per-record MIA at the typical scale of cross-silo medical FL is often weak — but the subject-level result is potent. They report both in the same paper without conflating them.

The pattern this paper adopts mirrors the literature's posture: report per-record MIA against the operational target on the card (where the target_advantage is conventionally pinned, following Kulynych et al. NeurIPS 2024 §3); report subject-MIA in the body prose with full audit-trail evidence (where the result lives in `results/sq1_subject/` and is referenced from the card's assurance_targets). The card stays a one-target governance object; the result records carry the complete attack profile.

## 5. What the engine does

`flta_eval/rules.py` and `yaps/engine/risk_engine.py` (both refreshed for schema 2.0):

- **RISKCAL-002** reads `risk_calibration.measured_advantage.value` and `risk_calibration.design_target.attack_target.target_advantage`. Fires AMBER when measured > target. Unchanged in shape from 1.2.
- **RISKCAL-004** *(new)* reads `risk_calibration.threat_profile` and the `evidence_class` of every `evidence_ref`. Fires AMBER when any evidence claim is `reproducible-record` for a deployment whose threat profile demands `signed-record` or stronger.
- **No subject-MIA-specific rule in 2.0**. The subject-MIA result record is one of many `required_artefacts`; absence triggers ASSUR-* (artefact missing), not RISKCAL-* (calibration breach). This is correct: the card is calibrated against per-record MIA, not against subject-MIA; missing subject-MIA evidence is an artefact completeness issue, not a calibration issue.

## 6. What this means for the paper

§6.1 (per-record MIA) reports LiRA and RMIA in the same subsection — the headline result the card calibrates against. §6.1' (subject-MIA) is a short subsection inside §6.1 reporting worst-subject TPR, with the explicit framing that subject-MIA is the complementary attack for cross-silo deployments where a subject's data spans multiple silos. §VII (limitations) cross-references the rule-engine choice: a future card targeting subject-level calibration would use a different RISKCAL-* rule, and the schema 2.0 design accommodates this without further change.

The card's `operational_interpretation` field carries one sentence pointing the reader at the subject-MIA result file. That is the right level of card-side attention — enough for the reader to find the result, not so much that the calibration shape blurs.

## 7. References

- **Carlini, Chien, Nasr, Song, Terzis, Tramèr, "Membership Inference Attacks From First Principles," IEEE S&P 2022, §3 and §6** — worst-record TPR-at-low-FPR as the per-record metric; the explicit framing that conflating attack profiles is the dominant over-reading.
- **Suri, Kaushik et al., "Subject Membership Inference Attacks in Federated Learning," PoPETs 2023, §3** — subject-MIA introduced; explicit complementarity claim with per-record MIA.
- **Boenisch et al., "When the Curious Abandon Honesty," EuroS&P 2023, §5** — threat-profile conflation as the most common over-reading of FL privacy claims; cited for the broader principle that single fields holding multiple calibrations are governance-fragile.
- **Mitchell et al., "Model Cards for Model Reporting," ACM FAccT 2019, §4** — the model-cards-as-dumping-grounds anti-pattern this decision avoids.
- **Kulynych, Hsu, Troncoso, Kasiviswanathan, "Attack-Aware Noise Calibration for Differential Privacy," NeurIPS 2024, §3** — the f-DP-to-attack-rate mapping that pins target_advantage to a single attack; cited as the operational anchor for the one-target governance shape.

---

*Last updated: 2026-06-03. Update if a future schema version revisits the one-target-per-card decision or if a subject-level calibration rule is added to the engine.*
