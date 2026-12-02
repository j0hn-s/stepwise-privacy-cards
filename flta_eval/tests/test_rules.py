"""Unit tests for flta_eval.rules, focused on SOLID-SCOPE-001.

SOLID-SCOPE-001 is the operationalisation of roadmap item 6 ("make the
Solid governance gate real"): it compares a subject's signed consent.scope
against what the card's declared pet_components actually need, and fires
RED (excluding the subject) on a mismatch. These tests exercise the gate
directly — no live CSS instance or docker needed, run with:

    pytest flta_eval/tests/test_rules.py -v
"""

from __future__ import annotations

from datetime import datetime, timezone

from flta_eval.rules import (
    REQUIRED_SCOPE_BY_PRIMITIVE,
    project_residual_for_subject,
    solid_scope_001,
)


def _card(pet_ids: list[str]) -> dict:
    return {"pet_components": [{"primitive_id": pid} for pid in pet_ids]}


def _pod(subject_id: str, scope: list[str] | None) -> dict:
    pod = {"subject_id": subject_id}
    if scope is not None:
        pod["consent"] = {
            "patient_webid": f"https://example.org/{subject_id}#me",
            "scope": scope,
        }
    return pod


# ─── solid_scope_001 directly ────────────────────────────────────────────────

def test_scope_satisfied_fires_nothing():
    card = _card(["FL", "DP-C", "TEE"])
    pod = _pod("persona_000", ["read:imaging-slice", "participation-log:append-only"])
    assert solid_scope_001(pod, card) == []


def test_scope_missing_required_grant_fires_red():
    card = _card(["FL"])
    pod = _pod("persona_000", ["participation-log:append-only"])  # no read:imaging-slice
    findings = solid_scope_001(pod, card)
    assert len(findings) == 1
    f = findings[0]
    assert f.rule_id == "SOLID-SCOPE-001"
    assert f.severity == "RED"
    assert "FL requires 'read:imaging-slice'" in f.detail
    assert "persona_000" in f.detail


def test_pet_with_no_scope_requirement_is_silent():
    """TEE/DP-C/MPC aren't in REQUIRED_SCOPE_BY_PRIMITIVE — declaring them
    alone, with no matching grant, must not fire."""
    card = _card(["TEE", "DP-C", "MPC"])
    pod = _pod("persona_000", [])
    assert solid_scope_001(pod, card) == []


def test_absent_consent_is_not_this_rules_concern():
    """No consent at all is solid_consent_missing's finding, not this one's."""
    card = _card(["FL"])
    pod = _pod("persona_000", scope=None)
    assert solid_scope_001(pod, card) == []


def test_required_scope_mapping_is_the_documented_starter_set():
    """Guards against silently growing this mapping without updating the
    module docstring / roadmap note alongside it."""
    assert REQUIRED_SCOPE_BY_PRIMITIVE == {"FL": "read:imaging-slice"}


# ─── Integration via project_residual_for_subject ────────────────────────────

def test_project_residual_excludes_subject_on_scope_mismatch():
    card = _card(["FL"])
    pod = _pod("persona_000", ["participation-log:append-only"])
    pod.update({"withdrawal": {}, "jurisdiction": {"data_subject_jurisdiction": "EU"}})
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    proj = project_residual_for_subject(card, pod, now=now)
    assert proj["included"] is False
    assert "SOLID-SCOPE-001" in proj["firings"]


def test_project_residual_includes_subject_when_scope_covers_architecture():
    card = _card(["FL"])
    pod = _pod("persona_000", ["read:imaging-slice", "participation-log:append-only"])
    pod.update({
        "consent": {**pod["consent"], "expires_at": "2099-01-01T00:00:00Z",
                    "controller": "https://federation.example/controller/fl-bloodmnist-2026"},
        "withdrawal": {}, "jurisdiction": {"data_subject_jurisdiction": "EU"},
        "consent_signature_valid": True,
    })
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    proj = project_residual_for_subject(card, pod, now=now)
    assert "SOLID-SCOPE-001" not in proj["firings"]
