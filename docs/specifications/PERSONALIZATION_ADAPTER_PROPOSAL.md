# Draft proposal: Personalization Adapters as a T1 primitive (PA) + P-11 pairing (PA+TEE) + worked card

**Status: draft, unreviewed, not merged into `privacy-explorer`'s canonical catalogue.**

This document stages a candidate catalogue extension motivated by three 2026 preprints on
composable/deletable LLM personalization adapters (shared 2026-09-25, closely related to
work that could not be made public):

- arXiv:2604.21571 — Separable Expert Architecture for privacy-preserving LLM personalization
  (composable adapters + deletable user proxies)
- arXiv:2605.15156 — MeMo: Memory as a Model (modular per-user memory adapters)
- arXiv:2606.15734 — Retrievable Gradients (ReGrad): continual post-training without
  cumulative weight drift

All three propose structurally similar patterns — a modular, per-user artefact that is
composed with a shared base model and can be deleted — and all three leave the same gaps
open: no deletion-*verification* mechanism, no extraction/inversion audit, no
provenance/misuse-auditing story for indirect consumption.

**Update 2026-09-29 — checked against existing LoRA-privacy literature.** The advisor
flagged that prior work on privacy + LoRA likely already exists and may not consider
unlearning. Confirmed directly (6 of 7 shared links readable; the ACM one is paywalled,
403 from this environment):

| Paper | What it actually covers | Addresses unlearning/deletion-verification? |
|---|---|---|
| SPIE 13476-08 — "How private are your chat adapters?" | Membership inference *against* LoRA-fine-tuned chat adapters (title-confirmed; full text inaccessible here) | Not established from available content |
| arXiv:2507.09990 | DP-LoRA extended beyond fixed-rank matrices, federated setting | No |
| arXiv:2409.17538 | FFA-LoRA (freeze-A) — DP-SGD noise amplification is worse for standard LoRA; freezing one matrix improves the privacy/utility trade under federated DP | No |
| arXiv:2501.01672 | FHE-protected LoRA inference — defends adapter weights against *extraction* attacks specifically | No |
| GitHub `dp-lora` | Reference DP-SGD implementation for LoRA (vanilla + FFA), production-shaped | Explicitly no — repo README states this is out of scope |
| dl.acm.org/10.1145/3682068 | Inaccessible (403, paywalled) | Unknown |

**This sharpens rather than undermines the proposal.** The existing literature already
covers two of the four gaps originally listed against `PA` below: adapter *extraction* is
a studied attack with a proposed defence (FHE, arXiv:2501.01672), and *membership
inference* against LoRA adapters is an evaluated attack surface (SPIE 13476-08). DP-LoRA
variants (arXiv:2507.09990, 2409.17538, `dp-lora`) already give a training-time
mitigation layer. **None of the six address deletion-verification, cross-application
provenance, or multi-subject attribution** — those three remain the genuinely open part,
and the proposal below should cite the existing MIA/extraction/DP-LoRA work as
*established prior art to build on*, not imply the whole space is untouched.

**Deliberately kept out of `privacy-explorer/data/*.yaml` and out of
`yaps/schemas/privacy_card.schema.json` for now.** Editing the canonical catalogue is a
higher-cost, cross-project decision (`FRAMEWORK_VS_INSTANCE.md`'s "canonical eight" bar for
primitive expansion) — this stages the proposal in `stepwise-privacy-cards` first so it can
be reviewed before touching the shared repo. See the schema blocker noted below.

---

## 1. Draft T1 primitive entry — `PA`

```yaml
  - id: PA
    technique: "Composable Personalization Adapters (modular, deletable per-user/per-node fine-tuning)"
    family: architectural
    trust_model: >
      Shares FL's core instinct — raw personalization data is not centralised —
      but inverts FL's topology. FL folds many client updates into one retained
      global model and (typically) discards the individual updates once
      aggregated; PA keeps many small, individually-retrievable artefacts (one
      adapter per user or per shared context) which are composed with a shared
      base model at inference time and never aggregated away. The base-model
      operator is modelled as honest-but-curious with respect to adapter
      weights at rest, in transit, and during composition. Deletion of the
      adapter artefact is the primitive's headline privacy claim ("unlearning
      via deletion") but this trust model does NOT establish that deleting the
      artefact removes its influence from any output already generated,
      cached, distilled into another model, or memorised by a serving cache —
      that is a distinct, currently unverified claim (see EP-10 and
      bottleneck below). No deployed instance or third-party audit exists yet;
      current evidence is three concurrent, independently-arrived-at 2026
      preprints proposing near-identical architectures without resolving this
      gap.
    core_artefacts:
      - adapter provenance manifest (base model version, owning user/node
        identifier, training-data hash or reference, creation date)
      - composition/authorisation policy (which callers/applications may
        compose this adapter into a request, and for what declared purpose)
      - deletion/unlearning request log and verification evidence
      - extraction/inversion audit (can training data be recovered from the
        adapter weights, or from differencing base-model vs. composed-model
        outputs)
    bottleneck: >
      Extraction and membership-inference against LoRA-style adapters are
      already studied (arXiv:2501.01672 — FHE defence against extraction;
      SPIE 13476-08 — MIA evaluation of chat adapters) and DP-LoRA training
      variants already exist as a mitigation layer (arXiv:2507.09990,
      2409.17538, github.com/ashishSrivastava-19/dp-lora) — these are not
      open gaps, they are prior art to build on. Two gaps remain genuinely
      unaddressed by anything found to date. First, deletion-verification:
      none of the three source preprints, nor any of the six DP/MIA/extraction
      papers checked 2026-09-29, offers a way to audit that a deleted
      adapter's influence is actually gone from anything already generated —
      an unresolved instance of EP-10 (lifecycle controls), not a solved one,
      despite "unlearning" framing in the literature. Second, subject
      attribution: the architecture assumes one adapter maps to one data
      subject; a multi-party conversation or shared household context
      produces an adapter with no clean single owner, which the current card
      schema (one record ↔ one data subject) does not model.
    maturity_stage: 1
    maturity_notes: >
      Experimental / pre-deployment for the composable-adapter-plus-deletion
      architecture specifically. The underlying LoRA privacy-attack surface
      (extraction, MIA) has some deployment-adjacent evidence (DP-LoRA
      reference implementations, one MIA evaluation study); the
      deletion/unlearning and multi-subject-attribution questions have none.
      Proposed here as a draft T1 candidate, not yet merged into the
      canonical catalogue — flagging now so the gap is tracked rather than
      re-discovered later.
    key_references:
      - "arXiv:2604.21571 (2026) — Separable Expert Architecture for privacy-preserving LLM personalization"
      - "arXiv:2605.15156 (2026) — MeMo: Memory as a Model"
      - "arXiv:2606.15734 (2026) — Retrievable Gradients (ReGrad)"
      - "arXiv:2501.01672 — FHE-protected LoRA inference (extraction defence)"
      - "SPIE 13476-08 — How private are your chat adapters? (MIA evaluation)"
      - "arXiv:2507.09990; arXiv:2409.17538; github.com/ashishSrivastava-19/dp-lora — DP-LoRA training-time mitigation, no unlearning coverage"
```

## 2. Draft T2 pairing entry — `P-11` (PA + TEE)

```yaml
  - id: P-11
    pets: [PA, TEE]
    survey_paper_anchor: "Not in the survey paper — proposed 2026-09, no deployment evidence yet"
    exposure_problems: [EP-10, EP-01, EP-03]
    combination_logic: >
      The base model and the currently-composed adapter(s) are served from
      inside a hardware-isolated enclave; adapter weights are stored
      encrypted at rest and decrypted only inside the enclave for
      composition. Attestation confirms the composition/inference code has
      not been tampered with. Mirrors P-03 (FL + TEE)'s logic exactly,
      applied to the inverted topology: instead of protecting an aggregation
      step, TEE here protects the composition step and the at-rest adapter
      store from the serving-infrastructure operator.
    artefacts:
      - attestation report confirming enclave identity and measurement for
        the composition/inference service
      - adapter provenance manifest (see PA core_artefacts)
      - encrypted-at-rest adapter store with key management audit
      - side-channel mitigation declaration for the composition enclave
    advantage: >
      Closes the most immediate extraction surface — a serving-infrastructure
      operator (cloud provider, platform operator) can no longer read adapter
      weights directly. Reuses an already-deployment-documented pattern
      (confidential-computing LLM inference, e.g. Apple Private Cloud
      Compute, Mohan et al. 2024) rather than inventing new cryptography.
    shortcoming: >
      Does not address three of the four gaps named against this pairing to
      date: (1) it bounds nothing about what a composed *response* reveals
      about the adapter's training data — an adversary who can only query the
      model, not inspect the enclave, is untouched by this layer (needs DP-C
      on outputs, candidate future stack PA+TEE+DP-C); (2) it gives no
      mechanism to audit misuse (an authorised caller copying or repurposing
      an adapter outside its declared authorisation) — needs a cryptographic
      proof-of-authorised-use (candidate future stack PA+TEE+ZKP) or a
      governance-contract layer external to any T1 primitive (see the Solid
      node-level policy-engine model already used elsewhere in this project);
      (3) it does not resolve multi-subject attribution for shared/social
      adapters — a schema-level gap, not something any current T1/T2
      combination addresses; (4) TEE's usual residual risks apply unchanged
      (vendor trust, side channels, enclave memory limits constraining
      adapter/base-model size).
    confidence: theoretical
    first_documented: "2026"
    evidence_last_updated: "2026-09-25"
    references:
      - text: "arXiv:2604.21571 (2026) — Separable Expert Architecture for privacy-preserving LLM personalization"
        url: "https://arxiv.org/pdf/2604.21571"
      - text: "arXiv:2605.15156 (2026) — MeMo: Memory as a Model"
        url: "https://arxiv.org/pdf/2605.15156"
      - text: "arXiv:2606.15734 (2026) — Retrievable Gradients (ReGrad)"
        url: "https://arxiv.org/pdf/2606.15734"
      - text: "Mohan et al. (2024) — confidential-computing GPU inference for LLMs"
        url: ""
      - text: "Apple Security Engineering and Architecture (2024) — Private Cloud Compute"
        url: ""
```

## 3. Schema blocker (must be resolved before any card using `PA` validates)

`yaps/schemas/privacy_card.schema.json`'s `pet_components[].primitive_id` enum and
`stepwise_chain[].pet_added` enum both hard-code the current 11-value list (`DP, DP-L, DP-C,
MPC, HE, ZKP, SYN, FL, TEE, TRE, SDC`). `PA` is not in either enum. The card below will not
pass schema validation until both enums are extended — the same two-file change (`data/*.yaml`
+ schema enum) that landed `SDC` alongside its own T1 entry is the precedent to follow.

## 4. Draft worked-example card

```json
{
  "card_id": "CARD-personalization-adapter-tee-202609",
  "schema_version": "2.0",
  "title": "Composable Personalization Adapters — PA + TEE (proposed P-11 pattern)",
  "description": "Draft, unbuilt worked example: a consumer LLM personalization service where per-user LoRA-style adapters are trained on user interaction data and composed with a shared base model at inference time inside a TEE. Drafted to make the residual-risk claims in the collaborator-shared 2026 preprints checkable rather than asserted.",
  "created": "2026-09-25",
  "status": "draft",
  "authors": ["stepwise-privacy-cards — draft proposal, unreviewed"],
  "architecture_pattern": {
    "pairing_ref": "P-11",
    "custom": true,
    "custom_rationale": "P-11 and its PA primitive are proposed in this same draft, not yet merged into privacy-explorer's canonical T1/T2 tables."
  },
  "pet_components": [
    {
      "primitive_id": "PA",
      "role": "captures per-user preference/interaction history as a composable low-rank delta, trained per-user without modifying the shared base model; declared as the unit of deletion for withdrawal/unlearning requests",
      "implementation_status": "planned",
      "parameters": {
        "adapter_rank": 16,
        "base_model": "shared-base-llm-v1 (hypothetical)",
        "composition_mechanism": "runtime LoRA composition, one active adapter per session"
      },
      "parameter_notes": "No production instance exists; parameters are illustrative, drawn from the LoRA-style architecture described in arXiv:2604.21571 and arXiv:2605.15156."
    },
    {
      "primitive_id": "TEE",
      "role": "hosts the composition/inference step and the at-rest adapter store; isolates adapter weights from the serving-infrastructure operator",
      "implementation_status": "planned",
      "tooling": [
        {
          "name": "Confidential GPU inference (illustrative)",
          "notes": "No specific vendor selected; Mohan et al. 2024 and Apple Private Cloud Compute are the nearest deployed precedent for confidential LLM inference."
        }
      ],
      "parameters": {
        "side_channel_mitigations": "not yet specified"
      },
      "parameter_notes": "Attestation chain and enclave measurement not yet designed."
    }
  ],
  "trust_model": {
    "summary": "The base-model operator is honest-but-curious. A TEE isolates the composition step and adapter store from that operator. This card exists to make explicit that TEE alone leaves the personalization-specific threats — extraction, cross-application provenance, misuse, deletion-verification — unaddressed, rather than implying PA+TEE is a complete solution.",
    "threat_actors": [
      {
        "actor": "serving-infrastructure operator (cloud provider / platform operator)",
        "capability": "could inspect adapter weights or composition state at rest or in transit",
        "mitigated_by": "TEE — enclave isolates the composition step and adapter store",
        "residual_risk": "side-channel attacks and enclave vendor trust remain, as in any TEE deployment"
      },
      {
        "actor": "external application consuming personalized outputs indirectly (not the party that trained or holds the adapter)",
        "capability": "receives personalized responses without any enforceable record of what adapter, under what authorised purpose, produced them",
        "mitigated_by": "none currently",
        "residual_risk": "high — no primitive in the current T1 catalogue addresses cross-application provenance; candidate mitigation is a governance-contract layer external to PA+TEE (see Solid node-level policy-engine model), not yet designed for this pattern"
      },
      {
        "actor": "adversarial end-user or co-tenant of the serving infrastructure",
        "capability": "can query the composed model and attempt to extract or invert the adapter (recover training-conversation content) via differencing against the un-composed base model, or attempt membership inference on planted canary content",
        "mitigated_by": "none currently",
        "residual_risk": "unresolved — this is the actual attack surface an empirical harness would need to test, and no existing attack-battery signal function in this project's harness (per-record MIA, gradient inversion) transfers directly; see stepwise_chain step 1 notes"
      },
      {
        "actor": "party attempting to copy, redistribute, or reuse an adapter outside its declared authorisation",
        "capability": "could exfiltrate the adapter file if not held only inside the enclave's encrypted store, or could compose an authorised adapter for an unauthorised downstream purpose",
        "mitigated_by": "TEE partially (protects the file at rest); nothing protects against misuse within an authorised session",
        "residual_risk": "high — misuse auditing needs a cryptographic proof-of-authorised-use (candidate: PA+TEE+ZKP), not built in this card"
      }
    ],
    "out_of_scope_threats": [
      "multi-subject/social adapters (an adapter trained on a shared or multi-party conversation with no single clean data-subject owner) — schema-level gap, not addressed by any pairing in the current catalogue",
      "formal bound on what a composed response reveals about training content — needs a DP-C layer (candidate future stack PA+TEE+DP-C), not present in this card",
      "verifying that a deleted adapter's influence is actually removed from prior outputs, caches, or any distilled downstream model — an open research problem named directly by all three source preprints, not solved by any known technique"
    ]
  },
  "assurance_targets": {
    "required_artefacts": [
      { "artefact": "adapter provenance manifest", "status": "missing" },
      { "artefact": "attestation report for composition/inference enclave", "status": "planned" },
      { "artefact": "deletion/unlearning verification audit", "status": "missing", "notes": "No known technique exists to produce this evidence today — flagged as open in all three source preprints." },
      { "artefact": "composition/authorisation policy (which callers may invoke this adapter, for what purpose)", "status": "missing" },
      { "artefact": "extraction/inversion adversarial audit", "status": "missing", "notes": "This is the proposed subject of a future empirical harness." }
    ],
    "current_maturity_stage": 1,
    "maturity_justification": "No deployed instance exists anywhere. This card exists to make the residual-risk claims about this architecture pattern checkable and falsifiable rather than asserted in prose."
  },
  "governance_controls": {
    "output_control": "none",
    "access_control": "not yet defined",
    "change_control": "not yet defined",
    "audit_log": false
  },
  "deployment_context": {
    "sector_ref": "technology",
    "sub_sector": "consumer LLM personalization",
    "scale": "pilot"
  },
  "residual_risks": [
    { "risk": "Adapter extraction/inversion via query-based differencing against the base model", "severity": "high", "mitigation_path": "New attack-battery signal function needed (differencing-style, not classifier-confidence-style); no existing instrument in this project's harness transfers directly" },
    { "risk": "No clean per-subject attribution for adapters trained on multi-party/shared content", "severity": "high", "mitigation_path": "Open research problem — requires extending the card schema's one-record-one-subject assumption before any mitigation can even be specified" },
    { "risk": "Indirect/cross-application use with no enforceable provenance or purpose constraint", "severity": "high", "mitigation_path": "Governance-contract layer wired to the composition step (Solid node-level policy-engine pattern), not yet designed for this architecture" },
    { "risk": "Misuse (copying/redistribution/off-label reuse) of an authorised adapter", "severity": "medium", "mitigation_path": "Candidate stack PA+TEE+ZKP — cryptographic proof-of-authorised-use; not built" },
    { "risk": "Deletion of the adapter artefact does not verifiably remove its influence from already-generated outputs, caches, or distilled models", "severity": "high", "mitigation_path": "None known; open problem named directly by the three source preprints (EP-10)" }
  ],
  "utility_evidence": {
    "primary_metric": "not measured",
    "notes": "The utility/efficiency research question is deliberately left as a parallel, not-yet-populated axis on this card rather than folded into the risk fields above — consistent with this project's non-scalar comparative-risk framing."
  },
  "change_log": [
    { "date": "2026-09-25", "change": "Initial draft card created to test whether the PA primitive and P-11 pairing proposal are specifiable in schema-valid form", "author": "draft proposal" }
  ],
  "exposure_problem_refs": ["EP-10", "EP-01", "EP-03"],
  "stepwise_chain": [
    {
      "step": 0,
      "name": "Baseline — shared model, no personalization",
      "purpose": "Starting state: a single shared base model serves all users identically; no personalization, no per-user retained artefact.",
      "exposure_problem_ref": "baseline",
      "pet_added": "none",
      "trust_assumption_added": "trivial",
      "assurance_anchor": "n/a",
      "residual_risk": "Trivially safe with respect to personalization; no personalization utility."
    },
    {
      "step": 1,
      "name": "Introduce composable personalization adapters",
      "purpose": "Capture per-user preference/interaction history as a composable adapter without retraining or modifying the shared base model.",
      "exposure_problem_ref": "EP-10",
      "pet_added": "PA",
      "trust_assumption_added": "honest-but-curious serving-infrastructure operator; adapter store assumed protected by ordinary access control only",
      "assurance_anchor": "adapter provenance manifest (planned, not yet built)",
      "residual_risk": "Adapter is a persistent, individually retrievable artefact — extractable/invertible by anyone with access to the store; no deletion-verification mechanism exists; no per-subject attribution guarantee for shared content."
    },
    {
      "step": 2,
      "name": "Host composition inside a TEE",
      "purpose": "Protect the adapter store and the composition/inference step from the serving-infrastructure operator.",
      "exposure_problem_ref": "EP-03",
      "pet_added": "TEE",
      "trust_assumption_added": "hardware-anchored trust (vendor + attestation chain)",
      "assurance_anchor": "attestation report (planned, not yet built)",
      "residual_risk": "Closes operator-level extraction only. Query-based extraction/inversion by an end-user, cross-application provenance, misuse auditing, and deletion-verification all remain open — see residual_risks above. NOTE: this stack does not bound what a composed response reveals (would need PA+TEE+DP-C) and does not provide misuse auditing (would need PA+TEE+ZKP)."
    }
  ]
}
```
