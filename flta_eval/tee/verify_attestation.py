"""Verify a directory of attestation receipts (SQ-6).

    python -m flta_eval.tee.verify_attestation results/sq6/<hash>/attest/

Walks ``round_*.json``, verifies each receipt. For `mock`/`nitro` receipts the
enclave public key is read from ``enclave_pubkey.json`` in the same directory (a
JWK, as published by the SQ-6 runner). Exit 0 iff every receipt verifies.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from flta_eval.evidence.keys import Ed25519KeyPair
from flta_eval.tee.attestation import AttestationReceipt, verify_receipt


def _load_pubkey(attest_dir: Path) -> Ed25519PublicKey | None:
    jwk_path = attest_dir / "enclave_pubkey.json"
    if not jwk_path.exists():
        return None
    return Ed25519KeyPair.from_public_jwk(json.loads(jwk_path.read_text())["publicKeyJwk"])


def verify_dir(attest_dir: Path, *, expected_pcr0: str | None = None) -> tuple[bool, list[str]]:
    pubkey = _load_pubkey(attest_dir)
    results: list[str] = []
    ok_all = True
    for path in sorted(attest_dir.glob("round_*.json")):
        receipt = AttestationReceipt.from_dict(json.loads(path.read_text()))
        ok, reason = verify_receipt(receipt, expected_pcr0=expected_pcr0, enclave_pubkey=pubkey)
        ok_all = ok_all and ok
        results.append(f"{'OK ' if ok else 'FAIL'} round {receipt.round} [{receipt.mode}]: {reason}")
    if not results:
        results.append("no receipts found")
        ok_all = False
    return ok_all, results


def verify_nitro_document(
    doc_bytes: bytes,
    *,
    expected_pcr0: str | None = None,
    root_cert_pem_path: str | None = None,
    expected_user_data_hex: str | None = None,
) -> tuple[bool, str, dict]:
    """Verify a REAL AWS Nitro attestation document (CBOR/COSE_Sign1).

    Steps (AWS Nitro attestation format): CBOR-decode the COSE_Sign1; build and
    verify the certificate chain leaf→cabundle→AWS Nitro root (loaded from
    `root_cert_pem_path` / FLTA_NITRO_ROOT_CERT — we do not bundle a root cert);
    verify the ES384 COSE signature with the leaf key; check PCR0 against the
    pinned value; and check `user_data` equals the bound aggregate hash. Returns
    (ok, reason, parsed{pcr0,user_data,module_id}).

    Deps: cbor2 + cryptography. This runs on the host against the document the
    enclave produced; it cannot be exercised off-Nitro (no real document here),
    so it is validated on deployment (docs/TEE_RUNBOOK.md).
    """
    import os
    try:
        import cbor2
    except ImportError:
        return False, "cbor2 not installed (pip install cbor2 on the host)", {}
    from cryptography import x509
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives import hashes

    root_path = root_cert_pem_path or os.environ.get("FLTA_NITRO_ROOT_CERT")
    if not root_path or not os.path.exists(root_path):
        return False, ("AWS Nitro root cert not found; download the published root and set "
                       "FLTA_NITRO_ROOT_CERT (we never bundle a root of trust)"), {}

    cose = cbor2.loads(doc_bytes)                     # [protected, unprotected, payload, signature]
    protected, _unprotected, payload_bytes, signature = cose
    doc = cbor2.loads(payload_bytes)                  # the attestation document map
    pcrs = {int(k): v for k, v in doc["pcrs"].items()}
    pcr0 = pcrs[0].hex()
    user_data = (doc.get("user_data") or b"").hex()
    parsed = {"pcr0": pcr0, "user_data": user_data, "module_id": doc.get("module_id")}

    if expected_pcr0 is not None and pcr0 != expected_pcr0:
        return False, f"PCR0 mismatch (pinned {expected_pcr0[:12]}…, got {pcr0[:12]}…)", parsed
    if expected_user_data_hex is not None and user_data != expected_user_data_hex:
        return False, "user_data does not match the bound aggregate hash", parsed

    # Certificate chain: leaf (doc['certificate']) ← cabundle ← AWS root.
    leaf = x509.load_der_x509_certificate(doc["certificate"])
    chain = [x509.load_der_x509_certificate(c) for c in doc["cabundle"]]
    root = x509.load_pem_x509_certificate(open(root_path, "rb").read())
    # Verify each cert is signed by the next; last links to the AWS root.
    ordered = [leaf] + list(reversed(chain))
    for child, parent in zip(ordered, ordered[1:] + [root]):
        try:
            parent.public_key().verify(child.signature, child.tbs_certificate_bytes,
                                       ec.ECDSA(child.signature_hash_algorithm))
        except Exception as exc:
            return False, f"certificate chain verification failed: {exc}", parsed

    # COSE_Sign1 signature over Sig_structure = ["Signature1", protected, b"", payload].
    sig_structure = cbor2.dumps(["Signature1", protected, b"", payload_bytes])
    r, s = signature[: len(signature) // 2], signature[len(signature) // 2:]
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
    der_sig = encode_dss_signature(int.from_bytes(r, "big"), int.from_bytes(s, "big"))
    try:
        leaf.public_key().verify(der_sig, sig_structure, ec.ECDSA(hashes.SHA384()))
    except Exception as exc:
        return False, f"COSE signature verification failed: {exc}", parsed

    return True, "nitro attestation verified (chain + signature + PCR0 + user_data)", parsed


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: python -m flta_eval.tee.verify_attestation <attest_dir>", file=sys.stderr)
        return 2
    ok, lines = verify_dir(Path(sys.argv[1]))
    for line in lines:
        print(line)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
