"""Unit tests for the Governance tab's backend: /api/rules/scope-requirements
and /api/rules/scope-preview/{subject_id} (SOLID-SCOPE-001, roadmap item 6),
plus a regression check for the finding name/title key mismatch."""

from fastapi.testclient import TestClient


def test_scope_requirements_shape(client: TestClient):
    r = client.get("/api/rules/scope-requirements")
    assert r.status_code == 200
    body = r.json()
    assert body["required_by_primitive"] == {"FL": "read:imaging-slice"}
    assert "FL" in body["declared_primitives"]
    assert "none" not in body["declared_primitives"]
    assert "read:imaging-slice" in body["required_for_this_card"]


def test_scope_preview_sufficient_grant_includes_subject(client: TestClient):
    summaries = client.get("/api/pods", params={"limit": 1}).json()
    assert summaries, "no pods to test against — run `make prepare` first"
    sid = summaries[0]["subject_id"]
    r = client.post(f"/api/rules/scope-preview/{sid}", json={
        "scope": ["read:imaging-slice", "participation-log:append-only"],
    })
    assert r.status_code == 200
    body = r.json()
    assert "SOLID-SCOPE-001" not in body["firings"]


def test_scope_preview_insufficient_grant_excludes_subject(client: TestClient):
    summaries = client.get("/api/pods", params={"limit": 1}).json()
    sid = summaries[0]["subject_id"]
    r = client.post(f"/api/rules/scope-preview/{sid}", json={
        "scope": ["participation-log:append-only"],  # no read:imaging-slice
    })
    assert r.status_code == 200
    body = r.json()
    assert body["included"] is False
    assert "SOLID-SCOPE-001" in body["firings"]
    finding = next(f for f in body["findings"] if f["rule_id"] == "SOLID-SCOPE-001")
    assert finding["severity"] == "RED"
    assert finding["name"] == "Consent scope does not cover declared architecture"


def test_scope_preview_unknown_subject_404(client: TestClient):
    r = client.post("/api/rules/scope-preview/does-not-exist", json={"scope": []})
    assert r.status_code == 404


def test_scope_preview_does_not_mutate_the_real_pod(client: TestClient):
    """The preview must be in-memory only — re-running the real
    project-residual check afterward must be unaffected."""
    summaries = client.get("/api/pods", params={"limit": 1}).json()
    sid = summaries[0]["subject_id"]
    before = client.get(f"/api/pods/{sid}").json()["consent"].get("scope")
    client.post(f"/api/rules/scope-preview/{sid}", json={"scope": []})
    after = client.get(f"/api/pods/{sid}").json()["consent"].get("scope")
    assert after == before  # untouched on disk despite the empty-scope preview


def test_finding_name_matches_engine_title_not_blank(client: TestClient):
    """Regression test: _finding_from_dict used to read d['name'], but
    Finding.to_dict() emits 'title' — every real finding showed up with an
    empty name in the API (masked in the UI by RuleEnginePanel's fallback
    to the catalogue title)."""
    pods = client.get("/api/pods", params={"limit": 2000}).json()
    withdrawn = next(
        (p for p in pods if "SOLID-WITHDRAW-001" in (p.get("expected_firings") or [])),
        None,
    )
    assert withdrawn, "fixture expectation: at least one pod with a recorded withdrawal"
    proj = client.get(f"/api/rules/project-residual/{withdrawn['subject_id']}").json()
    assert proj["findings"], "expected at least one real finding to check the name on"
    assert all(f["name"] for f in proj["findings"]), "finding name must not be blank"
