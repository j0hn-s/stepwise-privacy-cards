"""Solid pod federation.

Each pod represents one *data subject* — one FL participant contributing
a slice of training data. Per-pod resources mirror the five Solid-pod
resource classes that the paper claims as the substrate for per-subject
metadata (docs/SCHEMAS.md §2).

Each pod carries (on disk):

  consent.jws            — JWS-signed Consent Receipt (real Ed25519,
                           produced via flta_eval.evidence.ConsentSigner)
  consent.jsonld         — the un-signed payload (for inspection by tools
                           that don't speak JWS)
  withdrawal.jsonld      — withdrawal log; non-empty entries exclude the
                           subject and trigger a lifecycle obligation
  jurisdiction.jsonld    — data-subject and operator jurisdictions
  participation.jsonld   — FL participation log (built by the FL loop)
  data.json              — pointer to the subject's data slice (indices into
                           the central NPZ; data not duplicated per pod)
  private_key.ed25519    — patient's Ed25519 private key (PKCS8 PEM)
  public_key.ed25519     — patient's Ed25519 public key (SPKI PEM)
  webid.jsonld           — minimal WebID document (carries public_key as a JWK)
  _pod.json              — SQ-2 ground-truth meta-record (expected inclusion,
                           expected firings). Would not exist in production.

The federation defaults to 500 patients per the CPSIoTSec experimental
scale. Half are positive (all checks pass); the other half are negative
across six failure modes calibrated to exercise the SOLID-* rule family.

The CSS-instance count (1, 2, 3 paper points; up to 5 dashboard) is
encoded by partitioning the patient WebIDs across instance hostnames at
provisioning time — see solid_deploy/populate.py.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np
from cryptography.exceptions import InvalidSignature

from flta_eval.audit import derive_seed
from flta_eval.evidence import (
    ConsentReceipt,
    ConsentSigner,
    ConsentVerifier,
    Ed25519KeyPair,
    generate_keypair,
    save_keypair,
)
from flta_eval.evidence.consent import offline_resolver_from_pods_dir


CONTROLLER_URI = "https://federation.example/controller/fl-bloodmnist-2026"
CONTROLLER_OTHER_URI = "https://federation.example/controller/other-study"
PURPOSE_AUTHORISED = ["research", "model-training"]
LAWFUL_BASIS = "Art. 6(1)(a) GDPR — consent + Art. 9(2)(j) — research"

# Federation size — scaled to the CPSIoTSec paper's 500-patient cohort
# (FLamby cross-silo regime; rare-disease cohort scale).
POD_FEDERATION_SIZE = 500
POSITIVE_SIZE = 250
NEGATIVE_SIZE = 250

# Failure-mode distribution for the negative set (sum = NEGATIVE_SIZE).
NEGATIVE_DISTRIBUTION = {
    "expired_consent": 62,
    "withdrawn": 50,
    "bad_signature": 38,
    "lifecycle_violation": 38,
    "missing_jurisdiction": 37,
    "controller_mismatch": 25,
}
assert sum(NEGATIVE_DISTRIBUTION.values()) == NEGATIVE_SIZE

# CSS-instance distribution — for dashboards / experiments that exercise
# the 1–5 instance count. The actual instance hostnames are filled in by
# solid_deploy/populate.py; this module just tags each pod with a
# *partition index* in [0, 4] so the higher-level orchestrator knows
# which instance to provision the pod against.
DASHBOARD_MAX_INSTANCES = 5


# ─── Resource shapes ─────────────────────────────────────────────────────────

@dataclass
class WithdrawalLog:
    subject_webid: str
    entries: list[dict] = field(default_factory=list)

    def to_jsonld(self) -> dict:
        return {
            "@context": "https://www.w3.org/ns/solid/consent/v1",
            "@type": "WithdrawalLog",
            "subject_webid": self.subject_webid,
            "entries": list(self.entries),
        }


@dataclass
class JurisdictionalTag:
    """Single coherent regulatory regime (no cross-border by default)."""
    data_subject_jurisdiction: str = "EU"
    controller_jurisdiction: str = "EU"
    operator_jurisdiction: str = "EU"
    cross_border_mechanism: str | None = None

    def to_jsonld(self) -> dict:
        return {
            "@type": "JurisdictionalTag",
            "data_subject_jurisdiction": self.data_subject_jurisdiction,
            "controller_jurisdiction": self.controller_jurisdiction,
            "operator_jurisdiction": self.operator_jurisdiction,
            "cross_border_mechanism": self.cross_border_mechanism,
        }


@dataclass
class ParticipationLog:
    subject_webid: str
    entries: list[dict] = field(default_factory=list)
    last_round: int | None = None

    def add_round(self, *, round_index: int, model_version: str, timestamp: str) -> None:
        self.entries.append({
            "round_index": round_index,
            "model_version": model_version,
            "timestamp": timestamp,
        })
        self.last_round = round_index

    def to_jsonld(self) -> dict:
        return {
            "@context": "https://federation.example/ns/fl-participation/v1",
            "@type": "ParticipationLog",
            "subject_webid": self.subject_webid,
            "entries": list(self.entries),
            "last_round": self.last_round,
        }


@dataclass
class Pod:
    """A single patient pod, complete with cryptographic identity."""
    subject_id: str
    webid: str
    pod_index: int                       # index into the data partition; -1 if none
    instance_index: int                  # 0..4 for the dashboard 1–5 instance band
    keypair: Ed25519KeyPair
    consent_receipt: ConsentReceipt
    consent_jws: str                     # the signed JWS of consent_receipt (may be invalid for negative pods)
    consent_jws_valid: bool              # ground truth — does signature verify?
    consent_payload: dict                # un-signed payload for jsonld inspection
    withdrawal: WithdrawalLog
    jurisdiction: JurisdictionalTag
    participation: ParticipationLog
    expected_inclusion: bool
    expected_firings: list[str]
    controller: str

    def write(self, base: Path) -> None:
        d = base / self.subject_id
        d.mkdir(parents=True, exist_ok=True)
        save_keypair(self.keypair, d)
        (d / "consent.jws").write_text(self.consent_jws, encoding="utf-8")
        (d / "consent.jsonld").write_text(
            json.dumps(self.consent_payload, indent=2, sort_keys=True), encoding="utf-8"
        )
        (d / "withdrawal.jsonld").write_text(
            json.dumps(self.withdrawal.to_jsonld(), indent=2, sort_keys=True), encoding="utf-8"
        )
        (d / "jurisdiction.jsonld").write_text(
            json.dumps(self.jurisdiction.to_jsonld(), indent=2, sort_keys=True), encoding="utf-8"
        )
        (d / "participation.jsonld").write_text(
            json.dumps(self.participation.to_jsonld(), indent=2, sort_keys=True), encoding="utf-8"
        )
        (d / "data.json").write_text(
            json.dumps({"partition_index": self.pod_index}, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        (d / "_pod.json").write_text(
            json.dumps({
                "subject_id": self.subject_id,
                "webid": self.webid,
                "pod_index": self.pod_index,
                "instance_index": self.instance_index,
                "expected_inclusion": self.expected_inclusion,
                "expected_firings": self.expected_firings,
                "consent_jws_valid": self.consent_jws_valid,
            }, indent=2, sort_keys=True),
            encoding="utf-8",
        )


# ─── Helpers ─────────────────────────────────────────────────────────────────

def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _webid_for(subject_id: str, instance_index: int) -> str:
    """Patient WebID URI. The instance index is encoded in the hostname so a
    federation populator can match WebIDs to CSS instances."""
    return f"https://patient-{subject_id}.css-instance-{instance_index}.example.org/profile/card#me"


def _make_consent_receipt(
    *,
    subject_webid: str,
    issued_at: datetime,
    not_after: datetime,
    receipt_id: str,
    controller: str = CONTROLLER_URI,
) -> tuple[ConsentReceipt, dict]:
    """Build a ConsentReceipt and the un-signed payload dict.

    The un-signed payload is what gets written to consent.jsonld; the
    ConsentReceipt object is what ConsentSigner signs.
    """
    receipt = ConsentReceipt(
        patient_webid=subject_webid,
        purpose="FL training on BloodMNIST classifier",
        granted_at=_iso(issued_at),
        expires_at=_iso(not_after),
        scope=["read:imaging-slice", "participation-log:append-only"],
        receipt_id=receipt_id,
    )
    payload = {
        "@context": "https://www.w3.org/ns/solid/consent/v1",
        "@type": "ConsentReceipt",
        **receipt.to_payload_dict(),
        "controller": controller,
        "lawful_basis": LAWFUL_BASIS,
        "purposes": PURPOSE_AUTHORISED,
        "withdrawable": True,
    }
    return receipt, payload


def _positive_pod(
    *,
    subject_id: str,
    pod_index: int,
    instance_index: int,
    rng: np.random.Generator,
    now: datetime,
) -> Pod:
    webid = _webid_for(subject_id, instance_index)
    kp = generate_keypair(webid)
    issued = now - timedelta(days=int(rng.integers(1, 200)))
    not_after = issued + timedelta(days=365)
    receipt, payload = _make_consent_receipt(
        subject_webid=webid,
        issued_at=issued,
        not_after=not_after,
        receipt_id=f"rcpt-{subject_id}",
    )
    jws = ConsentSigner(kp).sign(receipt)
    return Pod(
        subject_id=subject_id,
        webid=webid,
        pod_index=pod_index,
        instance_index=instance_index,
        keypair=kp,
        consent_receipt=receipt,
        consent_jws=jws,
        consent_jws_valid=True,
        consent_payload=payload,
        withdrawal=WithdrawalLog(subject_webid=webid),
        jurisdiction=JurisdictionalTag(),
        participation=ParticipationLog(subject_webid=webid),
        expected_inclusion=True,
        expected_firings=[],
        controller=CONTROLLER_URI,
    )


def _negative_pod(
    *,
    subject_id: str,
    pod_index: int,
    instance_index: int,
    failure_mode: str,
    rng: np.random.Generator,
    now: datetime,
) -> Pod:
    pod = _positive_pod(
        subject_id=subject_id,
        pod_index=pod_index,
        instance_index=instance_index,
        rng=rng,
        now=now,
    )
    pod.expected_inclusion = False

    if failure_mode == "expired_consent":
        # Re-sign with an expired-validity payload.
        issued = now - timedelta(days=400)
        not_after = issued + timedelta(days=365)
        receipt, payload = _make_consent_receipt(
            subject_webid=pod.webid, issued_at=issued, not_after=not_after,
            receipt_id=f"rcpt-{subject_id}",
        )
        pod.consent_receipt = receipt
        pod.consent_payload = payload
        pod.consent_jws = ConsentSigner(pod.keypair).sign(receipt)
        pod.consent_jws_valid = True
        pod.expected_firings = ["SOLID-CONSENT-EXPIRED"]
    elif failure_mode == "withdrawn":
        pod.withdrawal.entries = [{
            "withdrawn_at": _iso(now - timedelta(days=int(rng.integers(1, 60)))),
            "reason": "subject request",
        }]
        pod.expected_firings = ["SOLID-WITHDRAW-001"]
    elif failure_mode == "bad_signature":
        # Sign with an unrelated key so verification fails. This is the most
        # important faithful change vs the previous mocked implementation:
        # the bad signature is now a *real* cryptographically-invalid JWS.
        unrelated = generate_keypair(pod.webid)
        # We have to pretend this unrelated key is the patient's — that means
        # signing with `unrelated` while the WebID document on disk still
        # advertises `pod.keypair.public_key`. The verifier will fetch the
        # WebID public key and reject the signature.
        pod.consent_jws = ConsentSigner(unrelated).sign(pod.consent_receipt)
        pod.consent_jws_valid = False
        pod.expected_firings = ["SOLID-CONSENT-SIGNATURE"]
    elif failure_mode == "lifecycle_violation":
        withdrawal_at = now - timedelta(days=30)
        pod.withdrawal.entries = [{
            "withdrawn_at": _iso(withdrawal_at),
            "reason": "subject request",
        }]
        pod.participation.add_round(
            round_index=99,
            model_version="model@2026-05-20",
            timestamp=_iso(withdrawal_at + timedelta(days=10)),
        )
        pod.expected_firings = ["SOLID-LIFECYCLE-001", "SOLID-WITHDRAW-001"]
    elif failure_mode == "missing_jurisdiction":
        pod.jurisdiction.data_subject_jurisdiction = ""
        pod.expected_firings = ["SOLID-JURIS-001"]
    elif failure_mode == "controller_mismatch":
        # Re-sign the consent against a different controller. Signature is
        # cryptographically valid but the rule engine catches the URI
        # mismatch.
        pod.consent_payload["controller"] = CONTROLLER_OTHER_URI
        pod.controller = CONTROLLER_OTHER_URI
        # Re-sign with the *same* receipt — the controller field is part of
        # the payload jsonld but not part of the JWS payload itself (which is
        # the ConsentReceipt dataclass shape). This is a deliberate design
        # choice: the JWS signs the formal consent receipt; the additional
        # context fields in consent.jsonld are not part of the JWS payload.
        # The SOLID-CONSENT-CONTROLLER rule reads consent.jsonld and catches
        # the mismatch against the deployment's declared controller URI.
        pod.consent_jws = ConsentSigner(pod.keypair).sign(pod.consent_receipt)
        pod.consent_jws_valid = True
        pod.expected_firings = ["SOLID-CONSENT-CONTROLLER"]
    else:
        raise ValueError(f"unknown failure_mode: {failure_mode}")
    return pod


# ─── Federation construction ─────────────────────────────────────────────────

def build_federation(
    master_seed: int = 20260603,
    now: datetime | None = None,
    n_partition_pods: int = 100,
    n_instances: int = 3,
) -> list[Pod]:
    """Build the 500-persona federation.

    `n_partition_pods` is the size of the data partition the FL training
    loop uses. Only the first `n_partition_pods` positive pods get a
    partition index assigned; remaining personae carry `pod_index = -1`
    (no data slice) and are exercised only by SQ-2's metadata rules.

    `n_instances` distributes patient WebIDs round-robin across that many
    CSS instances (1..5). The actual provisioning happens in
    solid_deploy/populate.py.
    """
    if not 1 <= n_instances <= DASHBOARD_MAX_INSTANCES:
        raise ValueError(f"n_instances must be in [1, {DASHBOARD_MAX_INSTANCES}]; got {n_instances}")

    now = now or datetime(2026, 6, 3, 12, 0, 0, tzinfo=timezone.utc)
    rng = np.random.default_rng(derive_seed(master_seed, "pods.federation.v2"))

    pods: list[Pod] = []
    for i in range(POSITIVE_SIZE):
        pi = i if i < n_partition_pods else -1
        instance = i % n_instances
        pods.append(_positive_pod(
            subject_id=f"persona_pos_{i:03d}",
            pod_index=pi,
            instance_index=instance,
            rng=rng,
            now=now,
        ))

    neg_modes: list[str] = []
    for mode, count in NEGATIVE_DISTRIBUTION.items():
        neg_modes.extend([mode] * count)
    rng.shuffle(neg_modes)
    for i, mode in enumerate(neg_modes):
        instance = i % n_instances
        pods.append(_negative_pod(
            subject_id=f"persona_neg_{i:03d}",
            pod_index=-1,
            instance_index=instance,
            failure_mode=mode,
            rng=rng,
            now=now,
        ))

    return pods


def write_federation(
    out_dir: Path,
    master_seed: int = 20260603,
    n_partition_pods: int = 100,
    n_instances: int = 3,
) -> dict:
    """Build and persist the pod federation. Returns a manifest dict."""
    out_dir.mkdir(parents=True, exist_ok=True)
    pods = build_federation(
        master_seed=master_seed,
        n_partition_pods=n_partition_pods,
        n_instances=n_instances,
    )
    entries: list[dict] = []
    for pod in pods:
        pod.write(out_dir)
        entries.append({
            "subject_id": pod.subject_id,
            "webid": pod.webid,
            "pod_index": pod.pod_index,
            "instance_index": pod.instance_index,
            "expected_inclusion": pod.expected_inclusion,
            "expected_firings": sorted(pod.expected_firings),
            "consent_jws_valid": pod.consent_jws_valid,
        })
    manifest = {
        "version": 3,
        "size": len(pods),
        "positive_count": POSITIVE_SIZE,
        "negative_count": NEGATIVE_SIZE,
        "negative_distribution": dict(NEGATIVE_DISTRIBUTION),
        "n_partition_pods": n_partition_pods,
        "n_instances": n_instances,
        "master_seed": master_seed,
        "entries": entries,
    }
    (out_dir / "_manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
    )
    return manifest


# ─── Rule-engine accessors ───────────────────────────────────────────────────

def _consent_signature_valid(pod_dir: Path) -> bool:
    """Verify the consent.jws on disk against the patient's WebID public key.

    Real cryptographic verification — no longer a mocked boolean.
    """
    jws_path = pod_dir / "consent.jws"
    if not jws_path.exists():
        return False
    pods_root = pod_dir.parent  # `pods/` directory
    try:
        resolver = offline_resolver_from_pods_dir(pods_root)
        verifier = ConsentVerifier(resolver)
        verifier.verify(jws_path.read_text(encoding="utf-8").strip())
        return True
    except (InvalidSignature, ValueError):
        return False
    except Exception:
        return False


def load_pod(pod_dir: Path) -> dict[str, Any]:
    """Read a pod's resources from disk for the rule engine."""
    return {
        "subject_id": pod_dir.name,
        "consent": json.loads((pod_dir / "consent.jsonld").read_text(encoding="utf-8")),
        "consent_signature_valid": _consent_signature_valid(pod_dir),
        "withdrawal": json.loads((pod_dir / "withdrawal.jsonld").read_text(encoding="utf-8")),
        "jurisdiction": json.loads((pod_dir / "jurisdiction.jsonld").read_text(encoding="utf-8")),
        "participation": json.loads((pod_dir / "participation.jsonld").read_text(encoding="utf-8")),
        "data": json.loads((pod_dir / "data.json").read_text(encoding="utf-8")),
        "_pod": json.loads((pod_dir / "_pod.json").read_text(encoding="utf-8")),
    }
