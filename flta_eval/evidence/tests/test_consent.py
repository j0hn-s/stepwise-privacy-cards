"""Unit tests for flta_eval.evidence.consent."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidSignature

from flta_eval.evidence.consent import (
    ConsentReceipt,
    ConsentSigner,
    ConsentVerifier,
    offline_resolver_from_pods_dir,
)
from flta_eval.evidence.keys import (
    WebIDDocument,
    generate_keypair,
    save_keypair,
)


# ─── Fixtures ────────────────────────────────────────────────────────────────

def _make_receipt(webid: str, receipt_id: str = "rcpt-001") -> ConsentReceipt:
    return ConsentReceipt(
        patient_webid=webid,
        purpose="FL training of BloodMNIST classifier",
        granted_at="2026-06-01T10:00:00Z",
        expires_at="2027-06-01T10:00:00Z",
        scope=["read:imaging-slice", "participation-log:append-only"],
        receipt_id=receipt_id,
    )


def _resolver_for_keypair(kp) -> callable:
    """Return a webid_resolver that knows about a single in-memory keypair."""
    doc = WebIDDocument.build(webid=kp.webid, public_jwk=kp.public_jwk())
    def _resolve(webid: str) -> dict:
        if webid != kp.webid:
            raise ValueError(f"Unknown webid {webid!r}")
        return doc
    return _resolve


# ─── Round-trip ──────────────────────────────────────────────────────────────

def test_sign_verify_roundtrip():
    kp = generate_keypair("did:web:patient-001.example.org")
    receipt = _make_receipt(kp.webid)

    signer = ConsentSigner(kp)
    verifier = ConsentVerifier(_resolver_for_keypair(kp))

    jws = signer.sign(receipt)
    recovered = verifier.verify(jws)

    assert recovered == receipt


def test_jws_has_three_parts():
    kp = generate_keypair("did:web:format.example.org")
    receipt = _make_receipt(kp.webid)
    jws = ConsentSigner(kp).sign(receipt)
    assert jws.count(".") == 2


# ─── Negative cases ──────────────────────────────────────────────────────────

def test_signer_rejects_mismatched_webid():
    kp = generate_keypair("did:web:signer.example.org")
    receipt = _make_receipt("did:web:different.example.org")
    with pytest.raises(ValueError, match="does not match signer webid"):
        ConsentSigner(kp).sign(receipt)


def test_tampered_payload_fails_verification():
    kp = generate_keypair("did:web:tamper.example.org")
    receipt = _make_receipt(kp.webid)
    jws = ConsentSigner(kp).sign(receipt)

    header, payload, sig = jws.split(".")

    # Build a different payload but reuse the original signature
    import base64
    altered_payload_dict = {**receipt.to_payload_dict(), "purpose": "an entirely different purpose"}
    raw = json.dumps(altered_payload_dict, separators=(",", ":"), sort_keys=True).encode("utf-8")
    altered_payload = base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")
    tampered_jws = f"{header}.{altered_payload}.{sig}"

    verifier = ConsentVerifier(_resolver_for_keypair(kp))
    with pytest.raises(InvalidSignature):
        verifier.verify(tampered_jws)


def test_wrong_signer_key_fails_verification():
    kp_signer = generate_keypair("did:web:signer.example.org")
    kp_unrelated = generate_keypair("did:web:signer.example.org")  # same webid, different key
    receipt = _make_receipt(kp_signer.webid)
    jws = ConsentSigner(kp_signer).sign(receipt)

    # The resolver returns the *unrelated* key for the same WebID — simulates a
    # WebID document substitution attack.
    verifier = ConsentVerifier(_resolver_for_keypair(kp_unrelated))
    with pytest.raises(InvalidSignature):
        verifier.verify(jws)


def test_malformed_jws_rejected():
    verifier = ConsentVerifier(lambda webid: {})  # never reached

    with pytest.raises(ValueError, match="expected 3 dot-separated parts"):
        verifier.verify("not.actually.a.jws")  # 4 parts

    with pytest.raises(ValueError, match="expected 3 dot-separated parts"):
        verifier.verify("two.parts")


def test_wrong_alg_rejected():
    """If a JWS arrives with a non-EdDSA alg, the verifier must refuse early
    rather than accepting whatever the resolver returns."""
    import base64

    # Build a structurally-valid JWS-shaped thing with alg=HS256
    header = json.dumps({"alg": "HS256", "typ": "consent-receipt+jws"}, separators=(",", ":"))
    payload = json.dumps({"patient_webid": "did:web:x"}, separators=(",", ":"), sort_keys=True)
    h64 = base64.urlsafe_b64encode(header.encode()).rstrip(b"=").decode("ascii")
    p64 = base64.urlsafe_b64encode(payload.encode()).rstrip(b"=").decode("ascii")
    fake_sig = base64.urlsafe_b64encode(b"x" * 64).rstrip(b"=").decode("ascii")
    bad_jws = f"{h64}.{p64}.{fake_sig}"

    with pytest.raises(ValueError, match="Unsupported alg"):
        ConsentVerifier(lambda webid: {}).verify(bad_jws)


# ─── Offline resolver ────────────────────────────────────────────────────────

def test_offline_resolver_finds_webid(tmp_path: Path):
    pods_dir = tmp_path / "pods"
    kp = generate_keypair("did:web:offline.example.org")
    save_keypair(kp, pods_dir / "persona_007")

    resolver = offline_resolver_from_pods_dir(pods_dir)
    doc = resolver(kp.webid)
    assert doc["@id"] == kp.webid


def test_offline_resolver_unknown_webid_raises(tmp_path: Path):
    pods_dir = tmp_path / "pods"
    kp = generate_keypair("did:web:known.example.org")
    save_keypair(kp, pods_dir / "persona_001")

    resolver = offline_resolver_from_pods_dir(pods_dir)
    with pytest.raises(ValueError, match="No WebID document with @id"):
        resolver("did:web:unknown.example.org")


def test_end_to_end_with_offline_resolver(tmp_path: Path):
    """Full signing + offline-verification round trip across a fresh pods dir."""
    pods_dir = tmp_path / "pods"
    kp = generate_keypair("did:web:e2e.example.org")
    save_keypair(kp, pods_dir / "persona_999")

    receipt = _make_receipt(kp.webid)
    jws = ConsentSigner(kp).sign(receipt)

    verifier = ConsentVerifier(offline_resolver_from_pods_dir(pods_dir))
    recovered = verifier.verify(jws)
    assert recovered == receipt


# ─── online_resolver_via_manifest ────────────────────────────────────────────
#
# These mock the HTTP layer (unittest.mock.patch on requests.get) — no live
# CSS needed. The live, unmocked end-to-end version of this same fix is
# solid_deploy/test_live_deployment.py::test_consent_jws_verifies_against_the_live_webid.

def _manifest(tmp_path: Path, subject_id: str, real_webid_url: str) -> Path:
    manifest_path = tmp_path / "populated_manifest.json"
    manifest_path.write_text(json.dumps({
        "entries": [{
            "subject_id": subject_id,
            "resources": {"webid.jsonld": real_webid_url},
        }],
    }))
    return manifest_path


def test_online_resolver_maps_symbolic_webid_to_real_url(tmp_path: Path, monkeypatch):
    from flta_eval.evidence.consent import online_resolver_via_manifest

    pods_dir = tmp_path / "pods"
    symbolic_webid = "https://patient-persona_042.css-instance-0.example.org/profile/card#me"
    kp = generate_keypair(symbolic_webid)
    save_keypair(kp, pods_dir / "persona_042")
    real_url = "http://localhost:3000/persona_042/webid.jsonld"
    manifest_path = _manifest(tmp_path, "persona_042", real_url)

    requested_urls = []

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return json.loads((pods_dir / "persona_042" / "webid.jsonld").read_text())

    def fake_get(url, **kwargs):
        requested_urls.append(url)
        return FakeResponse()

    monkeypatch.setattr("requests.get", fake_get)

    resolver = online_resolver_via_manifest(pods_dir, manifest_path)
    doc = resolver(symbolic_webid)

    assert requested_urls == [real_url], (
        "must GET the real, manifest-recorded URL — not the symbolic webid itself"
    )
    assert doc["@id"] == symbolic_webid


def test_online_resolver_unprovisioned_subject_raises_clear_error(tmp_path: Path):
    from flta_eval.evidence.consent import online_resolver_via_manifest

    pods_dir = tmp_path / "pods"
    symbolic_webid = "https://patient-persona_099.css-instance-0.example.org/profile/card#me"
    kp = generate_keypair(symbolic_webid)
    save_keypair(kp, pods_dir / "persona_099")
    # Manifest knows about a *different* subject — persona_099 was never populated.
    manifest_path = _manifest(tmp_path, "persona_000", "http://localhost:3000/persona_000/webid.jsonld")

    resolver = online_resolver_via_manifest(pods_dir, manifest_path)
    with pytest.raises(ValueError, match="not in"):
        resolver(symbolic_webid)


def test_online_resolver_unknown_webid_raises(tmp_path: Path):
    from flta_eval.evidence.consent import online_resolver_via_manifest

    pods_dir = tmp_path / "pods"
    manifest_path = _manifest(tmp_path, "persona_000", "http://localhost:3000/persona_000/webid.jsonld")
    resolver = online_resolver_via_manifest(pods_dir, manifest_path)
    with pytest.raises(ValueError, match="No WebID document with @id"):
        resolver("https://nobody.example.org/profile/card#me")
