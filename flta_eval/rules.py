"""FLTA-specific rule engine.

Three rule families on top of the yaps base rules:

- `COMP-*`     : composability hazards
                 - COMP-SECAGG-001  [Pasquini, Francati & Ateniese, ACM CCS 2022]
                 - COMP-GRADINV-001 [Hatamizadeh et al. 2023; Boenisch et al. 2023]
                 - COMP-TEEMPC-001  [Mo et al., MobiSys 2021; OLIVE 2022]
                 - COMP-JURIS-001   [ICO Anon CoP 2022; EU AI Act 2024]
- `SOLID-*`    : per-subject metadata fidelity
                 - SOLID-CONSENT-MISSING    (consent receipt absent)
                 - SOLID-CONSENT-EXPIRED    (consent receipt not_after in the past)
                 - SOLID-CONSENT-CONTROLLER (consent controller URI mismatch)
                 - SOLID-CONSENT-SIGNATURE  (consent signature fails verification)
                 - SOLID-WITHDRAW-001
                 - SOLID-LIFECYCLE-001 (participation log past a withdrawal)
                 - SOLID-JURIS-001
                 - SOLID-SCOPE-001 (consent.scope doesn't cover a declared PET —
                   roadmap item 6, "make the Solid governance gate real")

  The three CONSENT-MISSING/EXPIRED/CONTROLLER rules were previously one
  rule (`SOLID-CONSENT-001`) and have been split because a single rule ID
  conflated three semantically distinct findings — a reviewer reading a
  `SOLID-CONSENT-001` finding could not tell which condition fired
  without parsing the `detail` string. `SOLID-CONSENT-SIGNATURE` is the
  renamed `SOLID-CONSENT-002` for naming consistency across the family.
- `RISKCAL-*`  : operational DP reporting alongside (ε, δ)

The base yaps rules are loaded separately from `yaps/rules/rules.yaml`
via `yaps/engine/risk_engine.py`; this module evaluates only the
FLTA-specific rules. `evaluate_card` returns a combined report.

## Threshold provenance

`GRADINV_EPSILON_THRESHOLD = 4.0` is the per-round configured ε above
which gradient inversion is *practically* successful against realistic
FL configurations *without* secure aggregation, per:

- Hatamizadeh *et al.* (CVPR 2023, "Do gradient inversion attacks make
  federated learning unsafe?") — Table 2, ε = 4 admits partial input
  reconstruction; ε ≥ 8 admits high-fidelity reconstruction.
- Boenisch *et al.* (USENIX Security 2023, "When the curious abandon
  honesty") — §6, the bound where curious aggregators can reconstruct
  inputs from a small number of training rounds.

Below the threshold gradient inversion may still succeed under
adversarial-server attack settings; the rule is conservative for the
honest-but-curious profile that this evaluation tests.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SEVERITY_ORDER = {"RED": 3, "AMBER": 2, "GREEN": 1, "INFO": 0}

# Pinned per the citations above.
GRADINV_EPSILON_THRESHOLD = 4.0

# Roadmap item 6 ("make the Solid governance gate real", docs/STEPWISE_CARDS_ROADMAP.md):
# the minimum consent.scope grant each primitive needs before a card declaring it
# may run against a given subject's pod. Deliberately a starter mapping covering
# only the PET this project actually trains with (FL reads the subject's imaging
# slice locally each round) — extend as new primitives gain their own data-access
# pattern. A primitive with no entry here is assumed to require no subject-level
# data-access grant (e.g. TEE/DP-C/MPC are properties of the aggregation path, not
# of what they read from any one pod).
REQUIRED_SCOPE_BY_PRIMITIVE: dict[str, str] = {
    "FL": "read:imaging-slice",
}


@dataclass
class Finding:
    rule_id: str
    severity: str
    title: str
    detail: str
    source: str = "flta"

    def to_dict(self) -> dict:
        return {"rule_id": self.rule_id, "severity": self.severity,
                "title": self.title, "detail": self.detail, "source": self.source}


# ─── Card accessors ──────────────────────────────────────────────────────────


def _step_pets(card: dict) -> list[str]:
    return [s.get("pet_added", "") for s in card.get("stepwise_chain") or []]


def _primitive_ids(card: dict) -> list[str]:
    return [c.get("primitive_id", "") for c in card.get("pet_components") or []]


def _epsilon(card: dict) -> float | None:
    for c in card.get("pet_components") or []:
        if c.get("primitive_id") == "DP-C":
            eps = (c.get("parameters") or {}).get("epsilon")
            if eps is not None:
                return float(eps)
    return None


def _has_pet(card: dict, pid: str) -> bool:
    return pid in _primitive_ids(card) or pid in _step_pets(card)


_ACCEPTED = "accepted residual:"


def _accepts(card: dict, keyword: str) -> bool:
    needle = f"{_ACCEPTED} {keyword.lower()}"
    for s in card.get("stepwise_chain") or []:
        if needle in (s.get("residual_risk") or "").lower():
            return True
    return False


# ─── COMP-* composability rules ──────────────────────────────────────────────


def comp_secagg_001(card: dict) -> list[Finding]:
    """Secure-aggregation elusion [Pasquini, Francati & Ateniese, CCS 2022]."""
    if not _has_pet(card, "FL"):
        return []
    if _has_pet(card, "MPC"):
        return []
    if _accepts(card, "coordinator") or _accepts(card, "mpc"):
        return []
    return [Finding(
        rule_id="COMP-SECAGG-001",
        severity="RED",
        title="Secure-aggregation elusion is in scope",
        detail=("FL is declared without MPC and no step accepts the residual "
                "coordinator visibility. Model-inconsistency attacks against the "
                "coordinator are in scope (Pasquini et al., CCS 2022)."),
    )]


def comp_gradinv_001(card: dict) -> list[Finding]:
    """Gradient inversion at configured ε [Hatamizadeh 2023; Boenisch 2023]."""
    if not _has_pet(card, "FL"):
        return []
    eps = _epsilon(card)
    if eps is None or eps <= GRADINV_EPSILON_THRESHOLD:
        return []
    if _has_pet(card, "MPC") or _accepts(card, "gradient"):
        return []
    return [Finding(
        rule_id="COMP-GRADINV-001",
        severity="AMBER",
        title="Gradient inversion may remain practical at configured ε",
        detail=(f"DP-C ε={eps} exceeds the operational threshold (ε*={GRADINV_EPSILON_THRESHOLD}) "
                "pinned to Hatamizadeh et al. (CVPR 2023) §5 and Boenisch et al. "
                "(USENIX Security 2023) §6. Add MPC secure aggregation, tighten ε, "
                "or document the residual as accepted."),
    )]


def comp_teempc_001(card: dict) -> list[Finding]:
    """In-enclave coordinator visibility [Mo et al. 2021; OLIVE 2022]."""
    if not _has_pet(card, "TEE"):
        return []
    if _has_pet(card, "MPC"):
        return []
    if _accepts(card, "coordinator") or _accepts(card, "in-enclave"):
        return []
    return [Finding(
        rule_id="COMP-TEEMPC-001",
        severity="AMBER",
        title="In-enclave coordinator visibility is residual",
        detail=("TEE is declared without MPC; the in-enclave coordinator still "
                "observes per-client updates. Add MPC inside the enclave, or "
                "accept the residual explicitly in the chain."),
    )]


def comp_juris_001(card: dict) -> list[Finding]:
    """Cross-border mechanism missing [ICO Anon CoP 2022; EU AI Act 2024]."""
    j = card.get("jurisdictional_context") or {}
    subjects = set(j.get("data_subjects") or [])
    controllers = set(j.get("controllers") or [])
    operators = set(j.get("operators") or [])
    mechanism = j.get("cross_border_mechanism")
    if not subjects or not controllers:
        return []
    crosses = subjects != controllers or subjects != operators
    if crosses and not mechanism:
        return [Finding(
            rule_id="COMP-JURIS-001",
            severity="RED",
            title="Cross-border mechanism missing",
            detail=(f"Subjects {sorted(subjects)}, controllers {sorted(controllers)}, "
                    f"operators {sorted(operators)} span jurisdictions without a "
                    "`cross_border_mechanism` declared."),
        )]
    return []


COMP_RULES = [comp_secagg_001, comp_gradinv_001, comp_teempc_001, comp_juris_001]


# ─── RISKCAL-* operational DP reporting ──────────────────────────────────────


def riskcal_001(card: dict) -> list[Finding]:
    """DP declared but no `risk_calibration.attack_target` block."""
    if not _has_pet(card, "DP-C"):
        return []
    rc = card.get("risk_calibration") or {}
    if not rc.get("attack_target"):
        return [Finding(
            rule_id="RISKCAL-001",
            severity="GREEN",
            title="Consider an attack-rate calibration",
            detail=("DP is declared but no `risk_calibration.attack_target` block. "
                    "An operational attack-rate bound makes the privacy claim "
                    "legible without re-derivation from ε."),
        )]
    return []


def riskcal_002(card: dict, measured: dict | None = None) -> list[Finding]:
    """Measured advantage exceeds declared target."""
    if measured is None:
        return []
    rc = card.get("risk_calibration") or {}
    target = rc.get("attack_target") or {}
    target_adv = target.get("target_advantage")
    actual = measured.get("target_advantage")
    if target_adv is None or actual is None:
        return []
    if actual > target_adv:
        return [Finding(
            rule_id="RISKCAL-002",
            severity="AMBER",
            title="Measured advantage exceeds declared target",
            detail=(f"Measured target_advantage={actual:.4f} exceeds the declared "
                    f"target ({target_adv:.4f}) in `attack_target`."),
        )]
    return []


def riskcal_003(card: dict) -> list[Finding]:
    """`attack_target` declared but `evidence_ref` empty."""
    if not _has_pet(card, "DP-C"):
        return []
    rc = card.get("risk_calibration") or {}
    target = rc.get("attack_target") or {}
    if target and not target.get("evidence_ref"):
        return [Finding(
            rule_id="RISKCAL-003",
            severity="AMBER",
            title="Calibration evidence reference missing",
            detail=("`risk_calibration.attack_target` is populated but `evidence_ref` "
                    "is empty; the calibration is not reproducible from the card "
                    "alone — point it at the result record under results/sq1/."),
        )]
    return []


def _collect_evidence_classes(obj) -> list[str]:
    """Recursively gather every `evidence_class` string under a card block."""
    out: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "evidence_class" and isinstance(v, str):
                out.append(v)
            else:
                out.extend(_collect_evidence_classes(v))
    elif isinstance(obj, list):
        for item in obj:
            out.extend(_collect_evidence_classes(item))
    return out


def riskcal_004(card: dict) -> list[Finding]:
    """Evidence class too weak for the declared threat profile.

    Operationalises the evidence-class hierarchy (and Naman's tamper-evidence
    concern): an honest-but-curious calibration is fine on a reproducible
    record, but a malicious-server claim cannot rest on coordinator-signed
    evidence alone — it needs countersigned / notarised evidence, which is named
    as future work. See `flta_eval/evidence/limits.py`.
    """
    rc = card.get("risk_calibration") or {}
    threat = rc.get("threat_profile")
    if not threat:
        return []
    from flta_eval.evidence import limits

    classes = _collect_evidence_classes(rc)
    if not classes:
        return []
    best = max((limits.strength(c) for c in classes), default=0)
    req = limits.required_strength(threat)
    if best >= req:
        return []
    req_name = next(
        (c for c in limits.EVIDENCE_ORDER if limits.strength(c) == req), "a stronger class"
    )
    return [Finding(
        rule_id="RISKCAL-004",
        severity="AMBER",
        title="Evidence class too weak for threat profile",
        detail=(
            f"Threat profile {threat!r} requires evidence_class ≥ '{req_name}' "
            f"(strength {req}); the strongest calibration evidence on the card is "
            f"strength {best}. Coordinator-signed evidence is insufficient for this "
            f"profile — countersigned / notarised evidence is named as future work."
        ),
    )]


RISKCAL_RULES = [riskcal_001, riskcal_003, riskcal_004]


# ─── SOLID-* per-subject metadata rules ──────────────────────────────────────


def _parse_iso(s: str) -> datetime | None:
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def solid_consent_missing(pod: dict, **_: Any) -> list[Finding]:
    consent = pod.get("consent") or {}
    if not consent:
        return [Finding("SOLID-CONSENT-MISSING", "RED", "Consent receipt absent",
                        f"Pod {pod.get('subject_id')} has no consent receipt.")]
    return []


def solid_consent_expired(pod: dict, *, now: datetime, **_: Any) -> list[Finding]:
    consent = pod.get("consent") or {}
    if not consent:
        return []  # absence is handled by solid_consent_missing
    # Schema 2.0 ConsentReceipt uses `expires_at`. Older 1.x cards used
    # `not_after`. Read either, in that order.
    expires_str = consent.get("expires_at") or consent.get("not_after") or ""
    expires_at = _parse_iso(expires_str)
    if expires_at is None or expires_at < now:
        return [Finding("SOLID-CONSENT-EXPIRED", "RED", "Consent receipt expired",
                        f"Pod {pod.get('subject_id')} expires_at={expires_str} "
                        f"is in the past relative to evaluation time {now.isoformat()}.")]
    return []


def solid_consent_controller(pod: dict, card: dict, **_: Any) -> list[Finding]:
    consent = pod.get("consent") or {}
    if not consent:
        return []
    expected_controller = (card.get("regulatory_context") or {}).get("controller_uri") \
        or "https://federation.example/controller/fl-bloodmnist-2026"
    if consent.get("controller") != expected_controller:
        return [Finding("SOLID-CONSENT-CONTROLLER", "RED", "Controller mismatch",
                        f"Pod {pod.get('subject_id')} consent controller="
                        f"{consent.get('controller')} ≠ deployment controller="
                        f"{expected_controller}.")]
    return []


def solid_consent_signature(pod: dict, **_: Any) -> list[Finding]:
    if not pod.get("consent_signature_valid", True):
        return [Finding("SOLID-CONSENT-SIGNATURE", "AMBER",
                        "Consent signature does not verify",
                        f"Pod {pod.get('subject_id')} signature failed mocked "
                        "verification against subject WebID.")]
    return []


def solid_withdraw_001(pod: dict, **_: Any) -> list[Finding]:
    entries = ((pod.get("withdrawal") or {}).get("entries")) or []
    if entries:
        return [Finding("SOLID-WITHDRAW-001", "RED", "Subject has withdrawn",
                        f"Pod {pod.get('subject_id')} withdrawal log has "
                        f"{len(entries)} entry/entries; subject is excluded.")]
    return []


def solid_lifecycle_001(pod: dict, **_: Any) -> list[Finding]:
    """Participation log shows a round timestamped *after* the most recent withdrawal."""
    entries = ((pod.get("withdrawal") or {}).get("entries")) or []
    if not entries:
        return []
    last_withdrawn = max(
        (_parse_iso(e.get("withdrawn_at", "")) for e in entries),
        key=lambda d: d or datetime.min.replace(tzinfo=timezone.utc),
        default=None,
    )
    if last_withdrawn is None:
        return []
    participation = (pod.get("participation") or {}).get("entries") or []
    for p in participation:
        ts = _parse_iso(p.get("timestamp", ""))
        if ts is not None and ts > last_withdrawn:
            return [Finding(
                "SOLID-LIFECYCLE-001", "RED",
                "FL participation recorded after withdrawal",
                f"Pod {pod.get('subject_id')} participation round "
                f"{p.get('round_index')} timestamped {p.get('timestamp')} is "
                f"after the most recent withdrawal at {last_withdrawn.isoformat()}. "
                "Lifecycle obligation: retrain or unlearn.",
            )]
    return []


def solid_juris_001(pod: dict, **_: Any) -> list[Finding]:
    j = pod.get("jurisdiction") or {}
    if not (j.get("data_subject_jurisdiction") or "").strip():
        return [Finding("SOLID-JURIS-001", "AMBER", "Jurisdictional tag missing",
                        f"Pod {pod.get('subject_id')} has no resolvable jurisdiction tag.")]
    return []


def solid_scope_001(pod: dict, card: dict, **_: Any) -> list[Finding]:
    """Consent scope does not cover a PET the card declares running.

    The operationalisation of roadmap item 6: `ConsentReceipt.scope` is
    signed and stored (flta_eval/evidence/consent.py) but was never
    compared against what the card's `pet_components` actually declare —
    the consent mechanism was a lifecycle/validity gate (present,
    unexpired), not yet a constraint checked against the architecture
    that will run. This rule is that comparison. Absence of consent
    entirely is solid_consent_missing's concern, not this rule's.
    """
    consent = pod.get("consent") or {}
    if not consent:
        return []
    granted = set(consent.get("scope") or [])
    declared_pets = set(_primitive_ids(card)) | set(_step_pets(card))
    missing = [
        f"{pid} requires {required!r}"
        for pid in sorted(declared_pets)
        if (required := REQUIRED_SCOPE_BY_PRIMITIVE.get(pid)) and required not in granted
    ]
    if missing:
        return [Finding(
            "SOLID-SCOPE-001", "RED", "Consent scope does not cover declared architecture",
            f"Pod {pod.get('subject_id')} consent.scope={sorted(granted)} does not "
            f"grant what the card's declared architecture needs: {'; '.join(missing)}. "
            "The card declares a computation this subject never authorised.",
        )]
    return []


SOLID_RULES = [
    solid_consent_missing, solid_consent_expired, solid_consent_controller,
    solid_consent_signature, solid_withdraw_001,
    solid_lifecycle_001, solid_juris_001, solid_scope_001,
]


# ─── Composite evaluators ────────────────────────────────────────────────────


def evaluate_card(card: dict, *, measured: dict | None = None,
                  yaps_findings: list[Finding] | None = None) -> dict:
    findings: list[Finding] = list(yaps_findings or [])
    for rule in COMP_RULES + RISKCAL_RULES:
        findings.extend(rule(card))
    findings.extend(riskcal_002(card, measured))

    summary = {"RED": 0, "AMBER": 0, "GREEN": 0, "INFO": 0}
    for f in findings:
        summary[f.severity] = summary.get(f.severity, 0) + 1
    if summary["RED"]:
        top = "RED"
    elif summary["AMBER"]:
        top = "AMBER"
    elif summary["GREEN"]:
        top = "GREEN"
    else:
        top = "INFO"
    return {"findings": [f.to_dict() for f in findings],
            "summary": summary, "top_severity": top}


def project_residual_for_subject(card: dict, pod: dict, *, now: datetime) -> dict:
    findings: list[Finding] = []
    findings.extend(solid_consent_missing(pod))
    findings.extend(solid_consent_expired(pod, now=now))
    findings.extend(solid_consent_controller(pod, card))
    findings.extend(solid_consent_signature(pod))
    findings.extend(solid_withdraw_001(pod))
    findings.extend(solid_lifecycle_001(pod))
    findings.extend(solid_juris_001(pod))
    findings.extend(solid_scope_001(pod, card))

    red = any(f.severity == "RED" for f in findings)
    amber = any(f.severity == "AMBER" for f in findings)
    included = not (red or amber)
    return {
        "subject_id": pod.get("subject_id"),
        "included": included,
        "firings": [f.rule_id for f in findings],
        "findings": [f.to_dict() for f in findings],
    }


def load_card(path: Path) -> dict:
    return json.loads(Path(path).read_text())
