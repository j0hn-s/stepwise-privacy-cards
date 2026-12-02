"""Inspectable test cases for SQ-6 TEE attestation.

These are the cases an operator (or reviewer) checks before trusting the SQ-6
ablation: a sim receipt is structurally valid but unsigned; a mock receipt
signs and verifies; tampering with the attested aggregate is caught; a
placeholder can never pass as a real attestation (mode/PCR0/key mismatches are
rejected). Run: `pytest flta_eval/tee/tests/ -v`.
"""

from __future__ import annotations

from dataclasses import replace

from flta_eval.evidence.keys import generate_keypair
from flta_eval.tee.attestation import (
    MOCK_PCR0,
    SIM_PCR0,
    attest_aggregate,
    verify_receipt,
)

TS = "2026-06-04T00:00:00Z"
AGG = b"aggregated-model-bytes-v1"


def test_sim_receipt_is_valid_but_unsigned():
    r = attest_aggregate(aggregate_bytes=AGG, round=0, n_clients=3, timestamp_utc=TS, mode="sim")
    assert r.signature is None and r.pcr0 == SIM_PCR0
    ok, reason = verify_receipt(r)
    assert ok and "NOT a hardware attestation" in reason


def test_mock_receipt_signs_and_verifies():
    kp = generate_keypair("https://enclave.example.org/webid#mock")
    r = attest_aggregate(aggregate_bytes=AGG, round=1, n_clients=3, timestamp_utc=TS,
                         mode="mock", enclave_keypair=kp)
    assert r.signature is not None and r.pcr0 == MOCK_PCR0
    ok, reason = verify_receipt(r, enclave_pubkey=kp.public_key)
    assert ok, reason


def test_tampered_aggregate_is_rejected():
    kp = generate_keypair("https://enclave.example.org/webid#mock")
    r = attest_aggregate(aggregate_bytes=AGG, round=2, n_clients=3, timestamp_utc=TS,
                         mode="mock", enclave_keypair=kp)
    tampered = replace(r, aggregate_sha256="deadbeef" * 8)  # claim a different aggregate
    ok, reason = verify_receipt(tampered, enclave_pubkey=kp.public_key)
    assert not ok and "signature failed" in reason


def test_mock_receipt_needs_a_key():
    kp = generate_keypair("https://enclave.example.org/webid#mock")
    r = attest_aggregate(aggregate_bytes=AGG, round=3, n_clients=3, timestamp_utc=TS,
                         mode="mock", enclave_keypair=kp)
    ok, reason = verify_receipt(r, enclave_pubkey=None)  # no trust material offered
    assert not ok and "requires an enclave public key" in reason


def test_wrong_key_is_rejected():
    kp = generate_keypair("https://enclave.example.org/webid#mock")
    other = generate_keypair("https://attacker.example.org/webid#x")
    r = attest_aggregate(aggregate_bytes=AGG, round=4, n_clients=3, timestamp_utc=TS,
                         mode="mock", enclave_keypair=kp)
    ok, _ = verify_receipt(r, enclave_pubkey=other.public_key)
    assert not ok


def test_pcr0_pinning_mismatch_is_rejected():
    r = attest_aggregate(aggregate_bytes=AGG, round=5, n_clients=3, timestamp_utc=TS, mode="sim")
    ok, reason = verify_receipt(r, expected_pcr0="ab" * 48)  # pinned to a different image
    assert not ok and "PCR0" in reason


def test_sim_cannot_masquerade_as_signed():
    # A sim receipt with a forged signature field must not verify as sim.
    r = attest_aggregate(aggregate_bytes=AGG, round=6, n_clients=3, timestamp_utc=TS, mode="sim")
    forged = replace(r, signature="Zm9yZ2Vk")
    ok, reason = verify_receipt(forged)
    assert not ok and "unexpectedly carries a signature" in reason


def test_nitro_is_not_synthesised_offline():
    import pytest
    with pytest.raises(NotImplementedError):
        attest_aggregate(aggregate_bytes=AGG, round=7, n_clients=3, timestamp_utc=TS, mode="nitro")
