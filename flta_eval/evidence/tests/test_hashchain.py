"""Unit tests for flta_eval.evidence.hashchain."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from flta_eval.evidence.hashchain import (
    ZERO_SHA256,
    HashChainAppender,
    HashChainVerifier,
)
from flta_eval.evidence.keys import generate_keypair


COORDINATOR_WEBID = "did:web:coordinator.example.org"


def _coord_keypair():
    return generate_keypair(COORDINATOR_WEBID)


def _model_bytes(seed: int) -> bytes:
    """Deterministic dummy model bytes for tests."""
    return f"model-state-seed-{seed}".encode("utf-8")


def _participants(n: int, prefix: str = "patient") -> list[str]:
    return [f"did:web:{prefix}-{i:03d}.example.org" for i in range(n)]


# ─── Round-trip ──────────────────────────────────────────────────────────────

def test_single_block_roundtrip(tmp_path: Path):
    kp = _coord_keypair()
    appender = HashChainAppender(tmp_path, kp)

    block = appender.append(
        round=0,
        model_bytes=_model_bytes(0),
        participants=_participants(3),
    )

    assert block.round == 0
    assert block.prev_block_sha256 == ZERO_SHA256
    assert block.coordinator_webid == COORDINATOR_WEBID
    assert block.partial_round is False
    assert block.unavailable_instances == []
    assert (tmp_path / "round_0000.json").exists()

    verifier = HashChainVerifier(tmp_path, kp.public_key)
    ok, errors = verifier.verify_all()
    assert ok, f"Expected clean verification, got errors: {errors}"


def test_three_block_chain_links_correctly(tmp_path: Path):
    kp = _coord_keypair()
    appender = HashChainAppender(tmp_path, kp)

    b0 = appender.append(round=0, model_bytes=_model_bytes(0), participants=_participants(3))
    b1 = appender.append(round=1, model_bytes=_model_bytes(1), participants=_participants(3))
    b2 = appender.append(round=2, model_bytes=_model_bytes(2), participants=_participants(3))

    assert b0.prev_block_sha256 == ZERO_SHA256
    assert b1.prev_block_sha256 == b0.block_sha256
    assert b2.prev_block_sha256 == b1.block_sha256

    ok, errors = HashChainVerifier(tmp_path, kp.public_key).verify_all()
    assert ok, errors


def test_partial_round_block_records_unavailable_instances(tmp_path: Path):
    kp = _coord_keypair()
    appender = HashChainAppender(tmp_path, kp)

    block = appender.append(
        round=0,
        model_bytes=_model_bytes(0),
        participants=_participants(2),  # one instance fell off, two remain
        partial_round=True,
        unavailable_instances=["did:web:css-instance-3.example.org"],
    )

    assert block.partial_round is True
    assert block.unavailable_instances == ["did:web:css-instance-3.example.org"]

    ok, errors = HashChainVerifier(tmp_path, kp.public_key).verify_all()
    assert ok, errors


# ─── Negative cases ──────────────────────────────────────────────────────────

def test_tampered_middle_block_detected(tmp_path: Path):
    kp = _coord_keypair()
    appender = HashChainAppender(tmp_path, kp)
    appender.append(round=0, model_bytes=_model_bytes(0), participants=_participants(3))
    appender.append(round=1, model_bytes=_model_bytes(1), participants=_participants(3))
    appender.append(round=2, model_bytes=_model_bytes(2), participants=_participants(3))

    # Tamper with round 1's stored model_sha256 — block_sha256 will no longer match
    target = tmp_path / "round_0001.json"
    data = json.loads(target.read_text(encoding="utf-8"))
    data["model_sha256"] = "f" * 64
    target.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    ok, errors = HashChainVerifier(tmp_path, kp.public_key).verify_all()
    assert not ok
    # First error should name round 1 with a block_sha256 mismatch
    assert any("Round 1" in e and "block_sha256 mismatch" in e for e in errors)


def test_wrong_signature_detected(tmp_path: Path):
    kp = _coord_keypair()
    appender = HashChainAppender(tmp_path, kp)
    appender.append(round=0, model_bytes=_model_bytes(0), participants=_participants(3))

    # Re-write the block with a different signature
    target = tmp_path / "round_0000.json"
    data = json.loads(target.read_text(encoding="utf-8"))
    # Replace the signature with one that's structurally valid but wrong
    import base64
    data["coordinator_signature"] = base64.urlsafe_b64encode(b"\x00" * 64).rstrip(b"=").decode("ascii")
    target.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    ok, errors = HashChainVerifier(tmp_path, kp.public_key).verify_all()
    assert not ok
    assert any("signature failed verification" in e for e in errors)


def test_chain_link_break_detected(tmp_path: Path):
    kp = _coord_keypair()
    appender = HashChainAppender(tmp_path, kp)
    appender.append(round=0, model_bytes=_model_bytes(0), participants=_participants(3))
    appender.append(round=1, model_bytes=_model_bytes(1), participants=_participants(3))

    # Modify round 1's prev_block_sha256 to break the chain link.
    # We have to recompute the block_sha256 so that the per-block check passes,
    # but the *link* check still fails.
    target = tmp_path / "round_0001.json"
    data = json.loads(target.read_text(encoding="utf-8"))
    data["prev_block_sha256"] = "a" * 64
    # Recompute block_sha256 from the modified content using the same algorithm
    from flta_eval.evidence.hashchain import _compute_block_sha256
    data["block_sha256"] = _compute_block_sha256(
        round=data["round"],
        timestamp_utc=data["timestamp_utc"],
        model_sha256_hex=data["model_sha256"],
        participants_sha256_hex=data["participants_sha256"],
        prev_block_sha256=data["prev_block_sha256"],
        coordinator_webid=data["coordinator_webid"],
        partial_round=data["partial_round"],
        unavailable_instances=data["unavailable_instances"],
    )
    # Resign by hand: we don't have the private key in this test, so the
    # signature will fail. That's fine — we are testing that the chain-link
    # check fires even before the signature does. The verifier records both
    # errors.
    target.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    ok, errors = HashChainVerifier(tmp_path, kp.public_key).verify_all()
    assert not ok
    assert any("prev_block_sha256 mismatch" in e and "Round 1" in e for e in errors)


def test_round_gap_detected(tmp_path: Path):
    """If round 1 is missing between round 0 and round 2, the verifier complains."""
    kp = _coord_keypair()
    appender = HashChainAppender(tmp_path, kp)
    appender.append(round=0, model_bytes=_model_bytes(0), participants=_participants(3))
    appender.append(round=2, model_bytes=_model_bytes(2), participants=_participants(3))

    ok, errors = HashChainVerifier(tmp_path, kp.public_key).verify_all()
    assert not ok
    assert any("Round-number gap" in e for e in errors)


def test_double_append_same_round_fails(tmp_path: Path):
    kp = _coord_keypair()
    appender = HashChainAppender(tmp_path, kp)
    appender.append(round=0, model_bytes=_model_bytes(0), participants=_participants(3))
    with pytest.raises(FileExistsError):
        appender.append(round=0, model_bytes=_model_bytes(0), participants=_participants(3))


def test_empty_chain_verifies_clean(tmp_path: Path):
    """A directory with no blocks is trivially OK — useful for fresh chains."""
    kp = _coord_keypair()
    ok, errors = HashChainVerifier(tmp_path, kp.public_key).verify_all()
    assert ok
    assert errors == []


def test_participants_hash_is_order_invariant(tmp_path: Path):
    """Same participant set, different insertion order, must hash the same."""
    kp = _coord_keypair()
    appender_a = HashChainAppender(tmp_path / "a", kp)
    appender_b = HashChainAppender(tmp_path / "b", kp)

    a = appender_a.append(
        round=0,
        model_bytes=_model_bytes(0),
        participants=["did:web:p1", "did:web:p2", "did:web:p3"],
    )
    b = appender_b.append(
        round=0,
        model_bytes=_model_bytes(0),
        participants=["did:web:p3", "did:web:p1", "did:web:p2"],
    )

    assert a.participants_sha256 == b.participants_sha256
