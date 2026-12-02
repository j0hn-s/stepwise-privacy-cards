# Cross-silo federation topology — design specification

This document specifies how the federated-learning evaluation models *sites* as
cross-silo clients, and how that topology folds in device heterogeneity. It is written
before the larger code change lands, so the model is settled and its open questions are
explicit. It supersedes the earlier "site = hosting label" behaviour described implicitly
in `flta_eval/pods.py` (round-robin `instance_index`).

## 1. Why this changes

The evaluation is the medical-CPS *instance* (C3) of the Privacy Explorer / YAPS framework
(C2). The conceptual basis — the privacy card schema (YAPS 2.0), the rule engine, and the
evidence-class hierarchy — is taken directly from Privacy Explorer; this evaluation exists
to verify, against a concrete deployment, the privacy claims that schema records. That
lineage is deliberate and must stay explicit: the contribution is *a way to evaluate and
verify an FL + DP deployment's privacy claims*, framed around the card schema, not a new
FL-DP mechanism.

Previously each *patient pod* was a Flower client and the site/CSS-instance count was a
pure hosting label (`instance_index = i % n_instances`), independent of the FL partition.
Consequently, changing the site count from 1 to 5 changed nothing about training or about
per-record membership inference — the saturation story (user-level ε amplification vs
flat/non-monotonic per-record TPR, see `docs/specifications/DASHBOARD_DESIGN.md` §4) was
trivially flat rather than a measured outcome.

We now model a **site as a silo**: a hospital or trust that holds many patients and
participates in cross-silo FL as a single client. This matches standard cross-silo medical
FL (FLamby, du Terrail et al. NeurIPS 2022; FeTS, Pati et al. Nat. Commun. 2022) and makes
the site count materially shape the FL topology, so the per-record saturation curve is a
real measurement.

## 2. The model

- **Silo = FL client.** There are `n_silos` ∈ [1, 5] silos. Each silo pools the records of
  the patients assigned to it and runs local DP-SGD; the coordinator performs cross-silo
  FedAvg over the silos (mean of silo deltas). This is the existing
  `flta_eval/fl.py:federated_train` behaviour applied to silo-pooled `pod_data` — each
  `pod_data[i]` entry is now *one silo*, not one patient.

- **Patients → silos with varying sizes.** The 100 partition-carrying patients (of the 500
  total; see `docs/specifications/` and [[settled-eval-scale]]) are distributed across the
  silos with **unequal sizes** to reflect real trusts (a large teaching hospital alongside
  smaller district trusts). Size distribution is selectable: `equal`, a pinned realistic
  `preset`, or explicit weights. The paper uses the pinned preset.

- **Device mix per silo.** Within a silo, each patient is assigned a device class —
  `hospital-server`, `edge-gateway`, or `wearable-simulator` (the SQ-7 classes in
  `flta_eval/device_heterogeneity.py`, anchored to Pati et al., Mo et al. DarkneTZ MobiSys
  2020, Rieke et al. npj Digital Medicine 2020). The mix can vary per silo. This unifies
  SQ-7 with the core topology rather than treating it as a bolt-on ablation.

- **Device mix → silo local-compute profile.** A silo's effective local-training profile
  is the mix-weighted blend of its patients' device-class multipliers
  (`local_steps`, `batch_size`, `clip_norm` from `DEFAULT_PROFILES`). A wearable-heavy silo
  therefore trains with fewer local steps, smaller batches, and tighter clipping than a
  hospital-server-heavy silo. The deployment-level knobs (σ, base clip, T, secure
  aggregation) stay run-level; only local compute varies per silo.

## 3. What stays invariant (reproducibility)

- Every silo plan is a deterministic function of `(master_seed, namespace, n_silos,
  size_distribution, device_mix)`. No hand-tuning.
- The data-layer change produces silo-pooled `pod_data`; `federated_train` gains an
  *optional* `configs_per_client` argument (one `FLConfig` per silo). When it is `None`,
  behaviour is byte-identical to today, so the seven non-silo callers are unaffected.
- Silo-pooled `pod_data` is consumed identically by the target run and the shadow pool, so
  membership-inference semantics are preserved (a record's membership is still defined by
  whether it is in the training union).

## 4. Open questions (to iterate together)

These are deliberately unresolved; each needs a decision before the paper numbers are
pinned. Tracked in `docs/STATUS_OPEN_QUESTIONS.md`.

1. **DP accounting unit.** With silo = client, is the DP guarantee *per silo* (silo-level
   subsampling rate over `n_silos`) or still *per patient*? This changes `sample_rate` in
   `fl.rdp_epsilon` / the PRV accountant and therefore the reported ε. The current ε number
   must not be trusted until we settle this. (Cross-silo DP-FL: Geyer 2017; Girgis 2022.)
2. **Pinned paper preset.** Exact silo sizes for the headline 3-silo run (e.g. 50/30/20 of
   100 partition patients?) and the per-silo device mixes (should larger silos be more
   hospital-server-heavy?).
3. **Per-round device dropout.** `device_heterogeneity.simulate_dropout` is not yet wired.
   Modelling wearables dropping out per round requires `_FltaClient.fit` to subsample its
   pooled data per round by a dropout mask. Deferred; needed for a faithful availability
   story and for the hash-chain `partial_round` semantics (EVIDENCE_SCAFFOLDING §Q-EVID-5).
4. **Within-silo heterogeneity granularity.** We currently collapse a silo's device mix to
   one blended profile. A more faithful (and heavier) alternative is sub-client/hierarchical
   aggregation (device → silo → global). Is the blended profile sufficient for the claims?
5. **Subject/record → silo mapping for the attacks.** Per-record and per-subject MIA need to
   locate a target record/subject inside the pooled silo data. The silo plan must expose
   this mapping; confirm the attack harness consumes it without changing its statistics.
6. **Minimum silo count vs DP.** At `n_silos = 1` there is no cross-silo amplification and
   FedAvg degenerates to centralised DP-SGD; confirm this is the intended boundary case for
   the saturation panel's left endpoint.

## 5. Relationship to the rest of the harness

- `flta_eval/silos.py` (new) owns silo planning and silo-pooled data assembly; it reuses
  `device_heterogeneity.DEFAULT_PROFILES` and `assign_device_classes`.
- `flta_eval/runners/` (forthcoming) builds `RunSpec` → silo plan → `federated_train`, so
  notebooks and the dashboard share one topology and produce byte-identical records.
- SQ-2 (metadata fidelity) and the dashboard saturation panel read the silo plan to vary
  site count honestly.
- The card schema (`card/example_chain.json`) continues to record the deployment; the
  `pet_components` FL block gains the silo topology and device mix as parameters.

*Last updated: 2026-06-04. Update when the DP-accounting unit (Q1) or the paper preset (Q2)
is settled.*
