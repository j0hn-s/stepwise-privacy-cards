"""Trusted-execution (TEE) attestation for the SQ-6 ablation.

Models aggregating FL updates inside an AWS Nitro Enclave: the enclave forms the
aggregate and emits an attestation document (PCR measurements + signature) that
an independent verifier checks against a known enclave image (PCR0) and a trust
root. Three backends (`tee_mode`):

  * ``sim``   — aggregate in-process, synthesise a receipt with placeholder PCRs
                and NO signature. Exercises the verify path fully offline; it is
                NOT a hardware attestation and must never be presented as one.
  * ``mock``  — like sim, but the receipt is Ed25519-signed by a local "enclave"
                key, so the full signature-verification path runs without
                ``nitro-cli``. Still not a hardware root of trust.
  * ``nitro`` — parse a real AWS Nitro attestation document and verify it against
                the AWS root certificate (slots in when the operator's enclave is
                live; see docs/specifications/AWS_DEPLOYMENT.md).

The honest-limits framing (paper C5; `flta_eval/evidence/limits.py`): only
``nitro`` is a genuine hardware-rooted attestation. `sim`/`mock` are
reproducibility/plumbing aids and are labelled as such in every result record.
"""

from flta_eval.tee.attestation import (
    AttestationReceipt,
    MOCK_PCR0,
    SIM_PCR0,
    attest_aggregate,
    verify_receipt,
)

__all__ = [
    "AttestationReceipt",
    "SIM_PCR0",
    "MOCK_PCR0",
    "attest_aggregate",
    "verify_receipt",
]
