"""Unit tests for flta_eval.evidence.keys."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from flta_eval.evidence.keys import (
    Ed25519KeyPair,
    WebIDDocument,
    generate_keypair,
    load_keypair,
    save_keypair,
)


def test_generate_keypair_returns_ed25519_pair():
    webid = "did:web:patient-001.example.org"
    kp = generate_keypair(webid)
    assert kp.webid == webid
    assert kp.private_key is not None
    assert kp.public_key is not None
    # Public key is derivable from the private key — confirm they agree
    assert kp.public_key.public_bytes_raw() == kp.private_key.public_key().public_bytes_raw()


def test_public_jwk_roundtrip():
    kp = generate_keypair("did:web:test.example.org")
    jwk = kp.public_jwk()

    # Spec-required JWK fields
    assert jwk["kty"] == "OKP"
    assert jwk["crv"] == "Ed25519"
    assert jwk["alg"] == "EdDSA"
    assert "x" in jwk

    # Roundtrip back to a PublicKey
    rebuilt = Ed25519KeyPair.from_public_jwk(jwk)
    assert isinstance(rebuilt, Ed25519PublicKey)
    assert rebuilt.public_bytes_raw() == kp.public_key.public_bytes_raw()


def test_from_public_jwk_rejects_wrong_kty():
    with pytest.raises(ValueError, match="Expected OKP/Ed25519 JWK"):
        Ed25519KeyPair.from_public_jwk({"kty": "EC", "crv": "Ed25519", "x": "abc"})


def test_from_public_jwk_rejects_wrong_curve():
    with pytest.raises(ValueError, match="Expected OKP/Ed25519 JWK"):
        Ed25519KeyPair.from_public_jwk({"kty": "OKP", "crv": "X25519", "x": "abc"})


def test_save_and_load_keypair_roundtrip(tmp_path: Path):
    webid = "did:web:patient-042.example.org"
    kp = generate_keypair(webid)

    pod_dir = tmp_path / "persona_042"
    save_keypair(kp, pod_dir)

    # Three files should exist
    assert (pod_dir / "private_key.ed25519").exists()
    assert (pod_dir / "public_key.ed25519").exists()
    assert (pod_dir / "webid.jsonld").exists()

    loaded = load_keypair(pod_dir)
    assert loaded.webid == webid
    assert loaded.public_key.public_bytes_raw() == kp.public_key.public_bytes_raw()


def test_webid_document_contains_public_key(tmp_path: Path):
    kp = generate_keypair("did:web:test.example.org")
    save_keypair(kp, tmp_path / "pod")

    doc = json.loads((tmp_path / "pod" / "webid.jsonld").read_text(encoding="utf-8"))
    assert doc["@id"] == "did:web:test.example.org"
    assert doc["type"] == "Person"
    assert len(doc["publicKey"]) == 1

    # WebIDDocument.extract_public_key returns a usable PublicKey
    pk = WebIDDocument.extract_public_key(doc)
    assert isinstance(pk, Ed25519PublicKey)
    assert pk.public_bytes_raw() == kp.public_key.public_bytes_raw()


def test_extract_public_key_by_id(tmp_path: Path):
    kp = generate_keypair("did:web:multi.example.org")
    doc = WebIDDocument.build(webid=kp.webid, public_jwk=kp.public_jwk())

    # Default id is "#key-0"
    pk = WebIDDocument.extract_public_key(doc, key_id=f"{kp.webid}#key-0")
    assert pk.public_bytes_raw() == kp.public_key.public_bytes_raw()


def test_extract_public_key_missing_id_raises():
    kp = generate_keypair("did:web:missing.example.org")
    doc = WebIDDocument.build(webid=kp.webid, public_jwk=kp.public_jwk())

    with pytest.raises(ValueError, match="has no publicKey with id"):
        WebIDDocument.extract_public_key(doc, key_id="bogus#key")


def test_extract_public_key_empty_doc_raises():
    with pytest.raises(ValueError, match="has no publicKey entry"):
        WebIDDocument.extract_public_key({"@id": "did:web:empty.example.org"})
