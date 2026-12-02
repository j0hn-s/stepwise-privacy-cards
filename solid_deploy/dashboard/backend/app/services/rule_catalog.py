"""Human-readable catalogue of the rule engine — the single source the dashboard
and the paper both draw on to explain *how* risk is assigned.

The rule engine (`flta_eval.rules`) is a deterministic, auditable function from a
card (+ optional measured attack rates, + per-subject pod metadata) to a set of
findings, each with a severity. It is **not** a learned risk score: every finding
is a transparent predicate over declared fields, so a reviewer can see exactly why
a deployment was flagged and reproduce it. Three families encode three kinds of
reasoning:

  * COMP-*    — *composability*: does the declared stack of PETs actually close the
                attack it claims to? (e.g. FL without secure aggregation leaves the
                coordinator-visibility surface open.)
  * RISKCAL-* — *risk calibration*: is the privacy claim backed by an empirical
                attack-rate bound, with sufficient evidence for the threat profile?
  * SOLID-*   — *consent & lifecycle*: per-subject, is participation actually
                authorised right now (consent present, unexpired, controller-matched,
                not withdrawn, jurisdiction-tagged)?

Severities: RED = a claimed protection does not hold / a hard obligation is
breached; AMBER = a residual risk is in scope and unaccounted; GREEN = an advisory
to strengthen legibility; INFO = context. Keeping this catalogue separate from the
rule code means the dashboard explanation and the rule logic share one vocabulary
without the UI re-deriving it. Entries are keyed by the exact `rule_id` the engine
emits, so the frontend merges a live finding with its explanation by id.
"""

from __future__ import annotations

RULE_FAMILIES: dict[str, dict] = {
    "COMP": {
        "name": "Composability",
        "summary": "Checks that the declared composition of privacy-enhancing "
                   "technologies actually closes the attack surface it implies. "
                   "Privacy in a real deployment is composed; the hazards live in "
                   "the gaps between mechanisms, which a scalar ε cannot express.",
        "method": "Predicates over the card's declared PETs and stepwise chain. A "
                  "rule fires when a known attack remains in scope given what is "
                  "(not) declared, unless the chain explicitly records the residual "
                  "as accepted ('accepted residual: …').",
    },
    "RISKCAL": {
        "name": "Risk calibration",
        "summary": "Checks that a DP privacy claim is made legible by an empirical "
                   "attack-rate bound rather than ε alone, and that the supporting "
                   "evidence is strong enough for the stated adversary.",
        "method": "Compares the card's declared attack-rate target against the "
                  "measured worst-record advantage (from results/sq1/), and grades "
                  "the evidence_class of the calibration against the minimum the "
                  "threat profile requires (flta_eval/evidence/limits.py).",
    },
    "SOLID": {
        "name": "Consent & lifecycle",
        "summary": "Per-subject checks that a record's participation is actually "
                   "authorised at evaluation time — the decentralised-identity layer "
                   "the Solid pods carry. Projected across the federation, these give "
                   "the SQ-2 ground-truth firing set.",
        "method": "Predicates over each subject's pod metadata (consent receipt, "
                  "withdrawal log, participation log, jurisdiction tag), evaluated "
                  "against the deployment card and the current time.",
    },
}

RULE_CATALOG: dict[str, dict] = {
    "COMP-SECAGG-001": {
        "family": "COMP", "severity": "RED",
        "title": "Secure-aggregation elusion is in scope",
        "checks": "FL declared without MPC secure aggregation, and no step accepts "
                  "the residual coordinator visibility.",
        "method": "Fires if the card declares FL, does not declare MPC, and no chain "
                  "step accepts the coordinator/MPC residual.",
        "why_red": "An honest-but-curious or malicious coordinator can recover "
                   "per-client updates; the claimed protection is simply absent.",
        "references": ["Pasquini, Francati & Ateniese, CCS 2022 (eluding SecAgg)"],
        "mitigation": "Add MPC secure aggregation, or document the coordinator "
                      "visibility as an accepted residual in the chain.",
    },
    "COMP-GRADINV-001": {
        "family": "COMP", "severity": "AMBER",
        "title": "Gradient inversion may remain practical at the configured ε",
        "checks": "Central-DP ε exceeds an operational threshold pinned to the "
                  "gradient-inversion literature, with no MPC and no accepted residual.",
        "method": "Fires when the card's DP-C ε exceeds ε* (the threshold below which "
                  "reconstruction is empirically defeated — SQ-1b anchors this) and "
                  "neither MPC nor an accepted-gradient residual is present.",
        "why_red": "AMBER, not RED: ε above the threshold makes reconstruction "
                   "*plausible*, not certain — SQ-1b shows it is defeated by σ≥0.5.",
        "references": ["Hatamizadeh et al., CVPR 2023 §5", "Boenisch et al., USENIX Security 2023 §6"],
        "mitigation": "Tighten ε below ε*, add MPC, or accept the residual explicitly.",
    },
    "COMP-TEEMPC-001": {
        "family": "COMP", "severity": "AMBER",
        "title": "In-enclave coordinator visibility is residual",
        "checks": "A TEE is declared without MPC, so the in-enclave coordinator still "
                  "sees per-client updates.",
        "method": "Fires if the card declares TEE, not MPC, and no step accepts the "
                  "in-enclave/coordinator residual.",
        "why_red": "AMBER: attestation proves what code runs, but the trusted code "
                   "still observes plaintext updates unless MPC is composed inside.",
        "references": ["Mo et al. 2021", "Mo et al., OLIVE/VLDB 2023"],
        "mitigation": "Compose MPC inside the enclave, or accept the residual.",
    },
    "COMP-JURIS-001": {
        "family": "COMP", "severity": "RED",
        "title": "Cross-border transfer mechanism missing",
        "checks": "Declared data-subject / controller / operator jurisdictions span "
                  "borders with no cross_border_mechanism declared.",
        "method": "Fires when the jurisdictional_context sets differ and no "
                  "cross_border_mechanism is present.",
        "why_red": "A cross-border transfer without a lawful mechanism is a hard "
                   "compliance breach, independent of the technical privacy level.",
        "references": ["ICO Anonymisation CoP 2022", "EU AI Act 2024"],
        "mitigation": "Declare a lawful transfer mechanism, or keep processing in-region.",
    },
    "RISKCAL-001": {
        "family": "RISKCAL", "severity": "GREEN",
        "title": "Consider an empirical attack-rate calibration",
        "checks": "DP declared but no risk_calibration.attack_target block.",
        "method": "Advisory: fires when DP-C is present but no attack-rate target is "
                  "declared.",
        "why_red": "GREEN advisory: the claim is sound but not *legible* — an "
                   "attack-rate bound communicates realised risk without re-deriving "
                   "it from ε.",
        "references": ["Ponomareva et al., JAIR 2023 (operational DP reporting)"],
        "mitigation": "Add an attack_target (e.g. worst-record TPR at a fixed FPR).",
    },
    "RISKCAL-002": {
        "family": "RISKCAL", "severity": "AMBER",
        "title": "Measured advantage exceeds the declared target",
        "checks": "The empirically measured worst-record advantage is higher than the "
                  "target_advantage declared on the card.",
        "method": "Compares measured target_advantage (from the SQ-1 result record) "
                  "against the declared target; fires if measured > declared. This is "
                  "the rule that makes the empirical headline bite — it fired AMBER "
                  "in SQ-1a (measured 0.136 vs declared 0.03).",
        "why_red": "AMBER: the deployment is leakier than it claims, but within a "
                   "range that may be acceptable once surfaced and re-calibrated.",
        "references": ["Carlini et al., S&P 2022 (LiRA)"],
        "mitigation": "Re-calibrate the target to the measured rate, or strengthen DP.",
    },
    "RISKCAL-003": {
        "family": "RISKCAL", "severity": "AMBER",
        "title": "Calibration evidence reference missing",
        "checks": "attack_target is populated but its evidence_ref is empty, so the "
                  "calibration is not reproducible from the card alone.",
        "method": "Fires when DP-C is declared, attack_target is present, and "
                  "evidence_ref is empty.",
        "why_red": "AMBER: an unverifiable number is weaker than no number — point it "
                   "at the result record.",
        "references": ["(reproducibility discipline, DASHBOARD_DESIGN §6)"],
        "mitigation": "Set evidence_ref to the result record under results/sq1/.",
    },
    "RISKCAL-004": {
        "family": "RISKCAL", "severity": "AMBER",
        "title": "Evidence class too weak for the threat profile",
        "checks": "The strongest calibration evidence_class on the card is below the "
                  "minimum the declared threat_profile requires.",
        "method": "Grades each calibration evidence_class by strength "
                  "(reproducible → signed → hash-chain-committed → countersigned → "
                  "notarised) and compares the best against the threat profile's "
                  "required strength (flta_eval/evidence/limits.py).",
        "why_red": "AMBER: e.g. a malicious-server claim cannot rest on "
                   "coordinator-signed evidence (the coordinator is the adversary); "
                   "it needs countersigned/notarised evidence — named as future work.",
        "references": ["evidence-class hierarchy (paper §3)", "Naman tamper-evidence feedback"],
        "mitigation": "Strengthen the evidence (neutral witness / notarisation) or "
                      "narrow the declared threat profile.",
    },
    "SOLID-CONSENT-MISSING": {
        "family": "SOLID", "severity": "RED",
        "title": "Consent receipt absent",
        "checks": "The subject's pod carries no consent receipt.",
        "method": "Per-subject: fires when pod.consent is empty.",
        "why_red": "No lawful basis recorded for this subject's participation.",
        "references": [], "mitigation": "Obtain + store a signed consent receipt, or exclude the subject.",
    },
    "SOLID-CONSENT-EXPIRED": {
        "family": "SOLID", "severity": "RED",
        "title": "Consent receipt expired",
        "checks": "The consent receipt's expiry is in the past at evaluation time.",
        "method": "Per-subject: parses expires_at (or legacy not_after) and compares "
                  "to the evaluation time.",
        "why_red": "Participation is no longer authorised.",
        "references": [], "mitigation": "Renew consent or exclude + unlearn.",
    },
    "SOLID-CONSENT-CONTROLLER": {
        "family": "SOLID", "severity": "RED",
        "title": "Consent controller mismatch",
        "checks": "The consent's controller differs from the deployment controller.",
        "method": "Per-subject: compares consent.controller to the card's controller_uri.",
        "why_red": "Consent was given to a different controller — not transferable.",
        "references": [], "mitigation": "Re-consent to the actual controller, or exclude.",
    },
    "SOLID-CONSENT-SIGNATURE": {
        "family": "SOLID", "severity": "AMBER",
        "title": "Consent signature does not verify",
        "checks": "The consent receipt's signature fails verification against the "
                  "subject's WebID key.",
        "method": "Per-subject: checks consent_signature_valid.",
        "why_red": "AMBER: the receipt may be authentic but unverifiable as shown — a "
                   "limit of decentralised evidence (paper §7).",
        "references": [], "mitigation": "Re-fetch/repair the signed receipt from the pod.",
    },
    "SOLID-WITHDRAW-001": {
        "family": "SOLID", "severity": "RED",
        "title": "Subject has withdrawn",
        "checks": "The pod's withdrawal log has one or more entries.",
        "method": "Per-subject: fires when withdrawal.entries is non-empty; the "
                  "subject is excluded from training.",
        "why_red": "Continued use after withdrawal breaches the lifecycle obligation.",
        "references": [], "mitigation": "Exclude the subject; retrain/unlearn if already included.",
    },
    "SOLID-LIFECYCLE-001": {
        "family": "SOLID", "severity": "RED",
        "title": "FL participation recorded after withdrawal",
        "checks": "A participation-log round is timestamped after the most recent "
                  "withdrawal.",
        "method": "Per-subject: compares each participation timestamp to the latest "
                  "withdrawal time.",
        "why_red": "The subject's data was used after they withdrew — retrain/unlearn "
                   "is owed.",
        "references": [], "mitigation": "Trigger the retrain/unlearn obligation.",
    },
    "SOLID-JURIS-001": {
        "family": "SOLID", "severity": "AMBER",
        "title": "Jurisdictional tag missing",
        "checks": "The pod has no resolvable data-subject jurisdiction tag.",
        "method": "Per-subject: fires when jurisdiction.data_subject_jurisdiction is blank.",
        "why_red": "AMBER: cross-border reasoning (COMP-JURIS-001) cannot be applied "
                   "to an untagged subject.",
        "references": [], "mitigation": "Tag the subject's jurisdiction in the pod.",
    },
    "SOLID-SCOPE-001": {
        "family": "SOLID", "severity": "RED",
        "title": "Consent scope does not cover declared architecture",
        "checks": "The subject's signed consent.scope doesn't grant what the card's "
                  "declared pet_components actually need to read from this pod.",
        "method": "Per-subject: for every primitive_id the card declares, looks up "
                  "the scope grant it requires (flta_eval.rules.REQUIRED_SCOPE_BY_"
                  "PRIMITIVE) and fires if that grant is absent from consent.scope.",
        "why_red": "This is the governance gate itself, not a lifecycle check: "
                   "consent.scope was signed and stored but never compared against "
                   "the computation it's being used to authorise — the card could "
                   "declare an architecture the subject never actually consented to, "
                   "and nothing would catch it. (Roadmap item 6.)",
        "references": [], "mitigation": "Re-consent with the required scope grant, "
                      "narrow the card's declared architecture, or exclude the subject.",
    },
}


def catalog_payload() -> dict:
    """The full catalogue, for GET /api/rules/catalog."""
    return {
        "families": RULE_FAMILIES,
        "rules": RULE_CATALOG,
        "severity_legend": {
            "RED": "A claimed protection does not hold, or a hard obligation is breached.",
            "AMBER": "A residual risk is in scope and not yet accounted for.",
            "GREEN": "Advisory — strengthen the legibility of the claim.",
            "INFO": "Context.",
        },
        "engine_note": (
            "The rule engine is a deterministic, auditable function from card + "
            "measured attack rates + pod metadata to findings — not a learned score. "
            "Every finding is a transparent predicate, so a reviewer can see exactly "
            "why a deployment was flagged and reproduce it."
        ),
    }
