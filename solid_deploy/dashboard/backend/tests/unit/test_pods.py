"""Unit tests for /api/pods/*."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


def test_list_pods_returns_summaries(client: TestClient):
    r = client.get("/api/pods", params={"limit": 5})
    assert r.status_code == 200
    pods = r.json()
    assert len(pods) <= 5
    for p in pods:
        assert "subject_id" in p
        assert "webid" in p
        assert "pod_index" in p
        assert "instance_index" in p
        assert "expected_inclusion" in p
        assert "expected_firings" in p
        assert "consent_jws_valid" in p


def test_list_pods_filter_instance(client: TestClient):
    r = client.get("/api/pods", params={"limit": 10, "instance_index": 0})
    assert r.status_code == 200
    pods = r.json()
    for p in pods:
        assert p["instance_index"] == 0


def test_get_pod_detail_known(client: TestClient):
    summaries = client.get("/api/pods", params={"limit": 1}).json()
    assert summaries, "no pods to test against — run `make prepare` first"
    sid = summaries[0]["subject_id"]
    r = client.get(f"/api/pods/{sid}")
    assert r.status_code == 200
    detail = r.json()
    assert detail["subject_id"] == sid
    assert "consent" in detail
    assert "withdrawal" in detail
    assert "jurisdiction" in detail
    assert "participation" in detail
    assert isinstance(detail["consent_signature_valid_at_load"], bool)


def test_get_pod_detail_unknown(client: TestClient):
    r = client.get("/api/pods/does-not-exist")
    assert r.status_code == 404


@pytest.fixture()
def isolated_live_manifest(repo_root: Path):
    """Save/remove/restore solid_deploy/populated_manifest.json around a
    test so it's robust to whatever a real `populate.py` run (or a prior
    test) left lying around — tests write their own fixture content and
    always restore the real file (if any) afterward."""
    manifest_path = repo_root / "solid_deploy" / "populated_manifest.json"
    backup = manifest_path.read_text() if manifest_path.exists() else None
    if manifest_path.exists():
        manifest_path.unlink()
    try:
        yield manifest_path
    finally:
        if manifest_path.exists():
            manifest_path.unlink()
        if backup is not None:
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            manifest_path.write_text(backup)


def test_get_pod_detail_without_live_manifest_has_empty_resource_urls(
    client: TestClient, isolated_live_manifest: Path,
):
    """When populate.py hasn't been run (the common case — on-disk pod
    data exists independently of any live CSS deployment), resource_urls
    must be an empty dict, not a missing field or an error."""
    sid = client.get("/api/pods", params={"limit": 1}).json()[0]["subject_id"]
    detail = client.get(f"/api/pods/{sid}").json()
    assert detail["pod_url"] is None
    assert detail["resource_urls"] == {}


def test_get_pod_detail_with_live_manifest_surfaces_resource_urls(
    client: TestClient, isolated_live_manifest: Path,
):
    """Once populate.py's manifest exists and names this subject, its
    real pod_url/resource_urls must flow through to the API — this is
    what the Governance tab's pod explorer renders as clickable links."""
    sid = client.get("/api/pods", params={"limit": 1}).json()[0]["subject_id"]
    isolated_live_manifest.parent.mkdir(parents=True, exist_ok=True)
    isolated_live_manifest.write_text(json.dumps({
        "entries": [{
            "subject_id": sid,
            "pod_url": f"http://localhost:3000/{sid}/",
            "resources": {
                "webid.jsonld": f"http://localhost:3000/{sid}/webid.jsonld",
                "consent.jws": f"http://localhost:3000/{sid}/consent.jws",
            },
        }],
    }))
    detail = client.get(f"/api/pods/{sid}").json()
    assert detail["pod_url"] == f"http://localhost:3000/{sid}/"
    assert detail["resource_urls"]["webid.jsonld"] == f"http://localhost:3000/{sid}/webid.jsonld"


def test_pod_detail_live_fields_ignore_failed_manifest_entries(
    client: TestClient, isolated_live_manifest: Path,
):
    """A subject that failed to populate (recorded with an "error" key,
    per populate.py's own manifest format) must not be reported as live."""
    sid = client.get("/api/pods", params={"limit": 1}).json()[0]["subject_id"]
    isolated_live_manifest.parent.mkdir(parents=True, exist_ok=True)
    isolated_live_manifest.write_text(json.dumps({
        "entries": [{"subject_id": sid, "error": "400 Client Error"}],
    }))
    detail = client.get(f"/api/pods/{sid}").json()
    assert detail["pod_url"] is None
    assert detail["resource_urls"] == {}
