"""Attestation receipts for enclave-side aggregation (SQ-6).

A receipt commits to the aggregate that was produced inside the enclave plus the
enclave image measurement (PCR0). `verify_receipt` re-checks the receipt against
the expected PCR0 and, for signed modes, the enclave's public key — and refuses
a receipt whose mode does not match the trust material offered (so a `sim`
placeholder can never be mistaken for a real `nitro` attestation).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from flta_eval.evidence.keys import Ed25519KeyPair, _b64url, _b64url_decode

# Nitro PCRs are SHA-384 (48 bytes). These placeholders are deterministic and
# obviously-not-real so a sim/mock receipt is never confused with a measurement.
SIM_PCR0 = "00" * 48
MOCK_PCR0 = "11" * 48


@dataclass(frozen=True)
class AttestationReceipt:
    """An enclave attestation over one aggregated model.

    `signature` (base64url Ed25519 over the receipt's self-hash) and `signer`
    are present for `mock`/`nitro`, absent for `sim`.
    """

    mode: str                      # "sim" | "mock" | "nitro"
    round: int
    pcr0: str                      # enclave image measurement (hex)
    aggregate_sha256: str          # SHA-256 of the attested aggregate bytes
    n_clients: int
    timestamp_utc: str
    signature: str | None = None
    signer: str | None = None

    def doc_sha256(self) -> str:
        """Self-hash over every field except the signature (the signed payload)."""
        payload = {
            "mode": self.mode, "round": self.round, "pcr0": self.pcr0,
            "aggregate_sha256": self.aggregate_sha256, "n_clients": self.n_clients,
            "timestamp_utc": self.timestamp_utc, "signer": self.signer,
        }
        blob = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(blob).hexdigest()

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "AttestationReceipt":
        return AttestationReceipt(
            mode=d["mode"], round=int(d["round"]), pcr0=d["pcr0"],
            aggregate_sha256=d["aggregate_sha256"], n_clients=int(d["n_clients"]),
            timestamp_utc=d["timestamp_utc"],
            signature=d.get("signature"), signer=d.get("signer"),
        )


def _pcr0_for(mode: str) -> str:
    return {"sim": SIM_PCR0, "mock": MOCK_PCR0}.get(mode, SIM_PCR0)


def attest_aggregate(
    *,
    aggregate_bytes: bytes,
    round: int,
    n_clients: int,
    timestamp_utc: str,
    mode: str = "sim",
    enclave_keypair: Ed25519KeyPair | None = None,
    pcr0: str | None = None,
) -> AttestationReceipt:
    """Produce an attestation receipt over `aggregate_bytes`.

    `sim`: unsigned, placeholder PCR0. `mock`: signs the receipt self-hash with
    `enclave_keypair`. `nitro`: not synthesised here — a real run parses the AWS
    attestation document (raised as NotImplementedError so it can never silently
    fall back to a placeholder).
    """
    if mode == "nitro":
        raise NotImplementedError(
            "nitro attestation must come from a real enclave document; "
            "use mode='sim' or 'mock' offline (see flta_eval/tee/verify_attestation.py)"
        )
    agg_hash = hashlib.sha256(aggregate_bytes).hexdigest()
    receipt = AttestationReceipt(
        mode=mode,
        round=round,
        pcr0=pcr0 or _pcr0_for(mode),
        aggregate_sha256=agg_hash,
        n_clients=n_clients,
        timestamp_utc=timestamp_utc,
        signer=(enclave_keypair.webid if (mode == "mock" and enclave_keypair) else None),
    )
    if mode == "mock":
        if enclave_keypair is None:
            raise ValueError("mock mode requires an enclave_keypair to sign the receipt")
        sig = enclave_keypair.private_key.sign(bytes.fromhex(receipt.doc_sha256()))
        receipt = AttestationReceipt(**{**receipt.to_dict(), "signature": _b64url(sig)})
    return receipt


def verify_receipt(
    receipt: AttestationReceipt,
    *,
    expected_pcr0: str | None = None,
    enclave_pubkey: Ed25519PublicKey | None = None,
) -> tuple[bool, str]:
    """Verify a receipt. Returns (ok, reason).

    Trust material must match the mode: `mock`/`nitro` require a public key and a
    signature; `sim` must NOT carry a signature. PCR0 must equal `expected_pcr0`
    when pinned. This is what stops a placeholder being read as a real attestation.
    """
    if receipt.mode == "sim":
        if receipt.signature is not None:
            return False, "sim receipt unexpectedly carries a signature"
        if receipt.pcr0 != SIM_PCR0:
            return False, "sim receipt PCR0 is not the sim placeholder"
        if expected_pcr0 is not None and receipt.pcr0 != expected_pcr0:
            return False, f"PCR0 mismatch (pinned {expected_pcr0[:8]}…)"
        return True, "sim receipt structurally valid (NOT a hardware attestation)"

    if receipt.mode in ("mock", "nitro"):
        if expected_pcr0 is not None and receipt.pcr0 != expected_pcr0:
            return False, f"PCR0 mismatch (pinned {expected_pcr0[:8]}…, got {receipt.pcr0[:8]}…)"
        if enclave_pubkey is None:
            return False, f"{receipt.mode} receipt requires an enclave public key to verify"
        if not receipt.signature:
            return False, f"{receipt.mode} receipt has no signature"
        try:
            enclave_pubkey.verify(_b64url_decode(receipt.signature), bytes.fromhex(receipt.doc_sha256()))
        except InvalidSignature:
            return False, "attestation signature failed verification (tampered or wrong key)"
        return True, f"{receipt.mode} attestation verified"

    return False, f"unknown attestation mode {receipt.mode!r}"
