# Specification gaps — running note

A live record of scope and scale gaps between what the CPSIoTSec 2026 submission demonstrates and what a production deployment would need. Each entry names the gap, the reason it exists in the submission state, and the work it implies. This document is the single place we keep track of where the artefact stops short of its broader research aim, so that the paper's limitations section, the future-work direction, and any follow-up engineering all draw from the same list.

Update this document whenever a new gap is identified or a previously-listed gap is closed.

---

## Scale and federation

### G-SCALE-1 — 2-instance federation is a development minimum

The cross-IdP Solid federation is exercised at 1, 2, and 3 CSS instances for the paper (and up to 5 in the dashboard). A 2-instance deployment is the smallest non-trivial cross-IdP federation; it is not representative of the production scale the deployment pattern is meant to support.

- **Production target**: hospital consortia in published medical-FL deployments reach ~10 sites (Sheller et al. Sci. Rep. 2020) or ~20 hospitals (Dayan et al. Nat. Med. 2021); the most-cited extreme is 71 sites (Pati et al. Nat. Commun. 2022, FeTS).
- **Submission state**: 5 dashboard ceiling, 3 paper-evaluated ceiling.
- **Work this implies**: a follow-up engineering pass that extends the docker-compose deployment to host arbitrary CSS counts (limited by host resources), and an experimental campaign that runs the per-subject fidelity test (SQ-2) at 10, 20, 50 instances. The paper's §VII names this as the principal scale follow-up.

### G-SCALE-2 — 500 patients is rare-disease scale, not population scale

The deployment hosts 500 simulated patient identities, sitting inside the FLamby cross-silo regime (du Terrail NeurIPS D&B 2022) and matching real medical FL rare-disease cohort sizes (Andreux Nat. Med. 2023 — 650 patients).

- **Production target**: population-health FL deployments may run at tens of thousands of patients.
- **Submission state**: 500.
- **Work this implies**: the harness is parametrised on patient count; running at 5,000 or 50,000 is a matter of compute, not engineering. The rate at which the per-record MIA worst-case attack rate behaves at population scale is a separate research question and named as future work in §VII.

### G-SCALE-3 — 20 rounds of training is small

Production medical-FL deployments commonly run hundreds of rounds. We run 20 because the privacy-vs-utility curve we care about is observable at 20 and the audit-trail cost of each round is non-trivial (one hash-chain block, attestation receipt, accountant log entry).

- **Production target**: 100–500 rounds typical.
- **Submission state**: 20.
- **Work this implies**: run at 100 rounds for a sensitivity check; report whether the worst-record TPR plateau holds.

## Cryptographic evidence

### G-EVID-1 — No neutral third-party witness

The signed consent receipts and the coordinator-side hash chain protect against unilateral tampering, but both are signed by parties with a stake in the outcome. A patient can revoke and re-sign their consent retroactively (in principle); the coordinator controls the chain storage.

- **Production target**: a neutral witness service that countersigns participation logs (Solid CG "Trustless Cross-POD Verification" pattern; Rosenthal et al. arXiv:2310.05731 (2023) blockchain-driven usage control on Solid).
- **Submission state**: out of scope; named as future work in §VII.
- **Work this implies**: a small witness service in `privacy-explorer/workbench/` that receives signed VCs from pods and writes hash-chained receipts both sides can fetch. The schema 2.0 `evidence_class: countersigned-record` field is ready for this work; the engineering is ~2–3 sittings.

### G-EVID-2 — No notarisation against an external ledger

The hash chain is local to the deployment. Any reviewer with read access to the coordinator's storage can be persuaded that the chain is intact, but a reviewer without read access cannot verify time-of-commit. An external timestamp authority (e.g. OpenTimestamps, an in-toto Layer 2 anchor) would close this.

- **Production target**: chain anchored to a public ledger or notary service offering third-party time-of-commit attestation.
- **Submission state**: out of scope.
- **Work this implies**: `evidence_class: notarised` is in the schema 2.0 enum; the integration is a separate engineering task whose value depends on the dispute scenarios the deployment expects to face.

### G-EVID-3 — Patient key rotation not modelled

Each simulated patient has one Ed25519 keypair generated at `make prepare` time and used for the lifetime of the experiment. Real medical-CPS deployments rotate keys on 90-day-ish cycles tied to clinical credential infrastructure.

- **Production target**: WebID documents that carry a signing-key timeline; verifier walks the timeline at verification time.
- **Submission state**: single-key model; rationale in `docs/specifications/EVIDENCE_SCAFFOLDING.md` §7 Q-EVID-2.
- **Work this implies**: a follow-up paper on the witness service can include key rotation as a co-feature since both are about preserving evidence over time.

## Threat model

### G-THREAT-1 — Honest-but-curious server is the primary calibration

All calibration on the card is against `threat_profile: honest-but-curious-server`. The malicious-server profile is acknowledged in §VII as shifting ε* by approximately 2× (Boenisch et al. EuroS&P 2023, §5) but not run.

- **Production target**: cards should be calibrated against the *actual* deployment's threat model.
- **Submission state**: one profile, one calibration. The compromised-edge attack (SQ-8) is run as a sensitivity check, but the primary calibration on the card is honest-but-curious-server.
- **Work this implies**: re-running the full calibration suite under `threat_profile: malicious-server` is a single-flag change to the harness; the experimental campaign is a sitting.

### G-THREAT-2 — Hardware side-channel attacks not defended

The cloud-TEE (Nitro) does not defend against physical-layer side channels of the type demonstrated by tee.fail (2024). This is acknowledged in the deployment notes on the card and in §VII.

- **Production target**: a TEE substrate that defends against DDR5 row-buffer timing attacks. As of submission, no commodity cloud TEE does this consistently.
- **Submission state**: acknowledged limitation; out of scope.
- **Work this implies**: re-run the experiment on a hardware TEE (SGX, TrustZone) when economically feasible. The card's `device_class` enum already distinguishes `cloud-tee` from `hardware-tee` for the comparison.

## Attack coverage

### G-ATTACK-1 — Byzantine FL not addressed

We mount the compromised-edge attack (Boenisch §5 variant, SQ-8) but not Byzantine-FL attacks more broadly.

- **Production target**: a deployment using Byzantine-robust aggregation should report an additional set of measurements.
- **Submission state**: out of scope; named in §VII.
- **Work this implies**: an additional SQ-class (SQ-9?) for Byzantine measurements is a natural follow-up paper.

### G-ATTACK-2 — Model-extraction attacks not run

Reconstruction attacks on the *model* (rather than the training data) are out of scope.

- **Production target**: depending on the deployment's IP claims, model extraction may matter.
- **Submission state**: out of scope.
- **Work this implies**: not a priority for this paper's framing.

## Solid federation realism

### G-SOLID-1 — Simulated patient identities, not real WebIDs

The 500 patient WebIDs are project-scoped, generated at `make prepare` time. A production deployment sources WebIDs from the patients themselves through clinical-portal credential infrastructure.

- **Production target**: patient-authored WebIDs from clinical IdP services (NHS Login, MyChart-style, etc.).
- **Submission state**: simulated identities; the protocol semantics are faithful but the key-management threat model is not.
- **Work this implies**: a deployment study with a real clinical IdP is a natural next paper; out of scope here.

### G-SOLID-2 — Cross-IdP WebID resolution is local-only

The cross-IdP federation runs against locally-hosted CSS instances. Cross-IdP resolution across organisational boundaries (different DNS, different OIDC issuers, different ACL semantics) is the harder version of the problem.

- **Production target**: WebID resolution across organisational IdPs, with the per-IdP differences in ACL semantics surfaced to the rule engine.
- **Submission state**: local CSS instances modelling instance heterogeneity (one with stricter WAC, one with delayed withdrawal sync); cross-organisational realism is named as future work.
- **Work this implies**: a deployment study with two participating hospitals running their own CSS instances would close this gap.

## Workshop and reviewer validation

### G-WORKSHOP-1 — W1–W4 workshops not run

The card is intended to be read by humans; the framework is built out through workshops. The submission state has the workshop programme planned in `privacy-explorer/workshops/W1–W4` but the workshops have not been conducted.

- **Production target**: at least W1 and W2 run with external participants; results reported in a follow-up paper.
- **Submission state**: workshop framework documented; not run.
- **Work this implies**: workshop logistics (recruitment, scheduling, IRB if required) and follow-up writing. Out of scope for the CPSIoTSec 2026 submission.

---

## How this document is used

1. **Paper §VII (limitations)** imports from this list; the paper does not list a limitation that is not also recorded here.
2. **The follow-up paper backlog** is the closure pathway for each gap.
3. **Reviewer questions** that flag "what about X?" should map to a G-* entry; if they do not, this document is updated to add the missing entry.
4. **The dashboard** can surface a small "what we don't show" panel sourced from this list; this is the cross-platform analogue of saying "we are honest about what we did not do".

*Last updated: 2026-06-03. Update whenever a new gap is identified, a gap is closed, or the paper's limitations section is rewritten.*
