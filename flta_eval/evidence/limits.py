"""Evidence-class hierarchy and its honest limits.

The YAPS schema 2.0 evidence-class hierarchy is the framework's answer to "how
much should a reviewer trust this artefact?". This module makes the hierarchy —
and, crucially, what each class does *not* provide — machine-readable, so the
rule engine (RISKCAL-004), the card, and the dashboard EvidencePanel all speak
from one source of truth.

The limits below are written directly against the collaborator feedback (Naman):
Solid pods are excellent for access control and user-centred reference, but pod
data is owner-controlled and can be deleted or modified, and a digital signature
on a record does not stop the holder from selectively disclosing or withholding
it. Tamper-evidence for *other* stakeholders therefore rests on the coordinator
hash-chain (which is signed by a party with a stake, so not neutral) and, in
future, on countersigned and notarised evidence. We do not over-claim Solid pods
as court-admissible dispute evidence (paper C5; SPEC_GAPS G-EVID-1/2).
"""

from __future__ import annotations

# Weakest → strongest. Strength is the 1-based index. "implemented" marks what
# the harness produces today; the rest are named as future work (the schema
# enum already carries them).
EVIDENCE_ORDER: tuple[str, ...] = (
    "reproducible-record",
    "signed-record",
    "hash-chain-committed",
    "countersigned-record",   # future work
    "notarised",              # future work
)

IMPLEMENTED: frozenset[str] = frozenset(
    {"reproducible-record", "signed-record", "hash-chain-committed"}
)

EVIDENCE_LIMITS: dict[str, dict] = {
    "reproducible-record": {
        "strength": 1,
        "implemented": True,
        "provides": "Anyone re-running the harness at the pinned config/seed/dataset hash reproduces the metric.",
        "does_not_provide": (
            "No cryptographic authenticity — the record is plain JSON and can be edited; "
            "trust rests entirely on re-execution, not on a signature."
        ),
    },
    "signed-record": {
        "strength": 2,
        "implemented": True,
        "provides": "Single-party Ed25519/JWS authenticity (e.g. a patient's consent receipt).",
        "does_not_provide": (
            "Does not stop the holder selectively disclosing, withholding, or deleting their "
            "pod copy (pod data is owner-controlled); a signature authenticates a record that "
            "is shown, not the completeness of what is shown. Not a neutral witness."
        ),
    },
    "hash-chain-committed": {
        "strength": 3,
        "implemented": True,
        "provides": (
            "Append-only, coordinator-signed tamper-evidence of the sequence of FL rounds the "
            "coordinator observed (per-round model + participant commitments)."
        ),
        "does_not_provide": (
            "Signed by a party with a stake in the outcome, so not neutral; a malicious "
            "coordinator could maintain an internally-consistent but false chain. Does not bind "
            "the pod owners, who retain a deletable copy."
        ),
    },
    "countersigned-record": {
        "strength": 4,
        "implemented": False,
        "provides": (
            "Both parties (pod owner + coordinator) sign, so neither can unilaterally modify or "
            "selectively rewrite the record — the direct answer to the gig-worker-reviews concern."
        ),
        "does_not_provide": "Still not a neutral third party; both signers have a stake.",
    },
    "notarised": {
        "strength": 5,
        "implemented": False,
        "provides": (
            "Anchored to an external timestamp authority / ledger — neutral, court-admissible "
            "tamper-evidence independent of either party."
        ),
        "does_not_provide": "Out of scope for this submission; named as future work.",
    },
}

# Minimum evidence strength a threat profile demands. honest-but-curious accepts
# a reproducible record (the standard calibration); a malicious client needs a
# signed record; a malicious *server* needs evidence not signed solely by that
# server — i.e. countersigned/notarised — which is future work, so a deployment
# claiming a malicious-server profile on today's evidence is intentionally
# flagged by RISKCAL-004.
THREAT_MIN_STRENGTH: dict[str, int] = {
    "honest-but-curious-server": 1,   # reproducible-record
    "malicious-client": 2,            # signed-record
    "malicious-server": 4,            # countersigned-record (not yet implementable)
}


def strength(evidence_class: str) -> int:
    """1-based strength of an evidence class; 0 if unknown."""
    info = EVIDENCE_LIMITS.get(evidence_class)
    return int(info["strength"]) if info else 0


def required_strength(threat_profile: str) -> int:
    """Minimum evidence strength a threat profile demands (default: reproducible)."""
    return THREAT_MIN_STRENGTH.get(threat_profile, 1)


def is_sufficient(evidence_class: str, threat_profile: str) -> bool:
    """Does `evidence_class` meet the bar for `threat_profile`?"""
    return strength(evidence_class) >= required_strength(threat_profile)
