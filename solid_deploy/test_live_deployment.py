"""Integration tests against a REAL running Solid deployment.

Unlike flta_eval/tests/ and the dashboard backend's tests/, these need
Docker + the CSS federation actually running. They auto-skip (not fail)
if CSS isn't reachable, so they're safe to leave in the general test
run but meaningful when you actually want to check the live Solid
integration end to end.

Run:
    cd solid_deploy && docker compose up -d   # wait for "healthy"
    cd .. && python -m pytest solid_deploy/test_live_deployment.py -v
"""

from __future__ import annotations

import sys
import time
import uuid
from pathlib import Path

import pytest
import requests

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from populate import (  # noqa: E402
    POD_RESOURCES,
    _create_account_and_pod,
    _data_json_acl_turtle,
    _dpop_proof,
    _fl_client_agent_webid,
    _pod_acl_turtle,
    _put_resource,
    provision_fl_client_agent,
    verify_cross_idp_write,
)

CSS_BASE = "http://localhost:3000"
CSS_BASE_2 = "http://localhost:3001"  # for the real cross-IdP tests only
PODS_DIR = HERE.parent / "pods"


def _css_reachable(url: str = CSS_BASE) -> bool:
    try:
        r = requests.get(f"{url}/.well-known/openid-configuration", timeout=2)
        return r.status_code == 200
    except requests.RequestException:
        return False


pytestmark = pytest.mark.skipif(
    not _css_reachable(),
    reason="CSS not reachable at localhost:3000 — run `docker compose up -d` in solid_deploy/ first",
)


def _populate_fresh_subject(css_base: str = CSS_BASE,
                             fl_client_agent_webid: str | None = None) -> dict:
    """Provision one real, uniquely-named pod and return everything needed
    to introspect it afterward (including the owner's own access token —
    something populate_pod() itself doesn't expose, but tests need to
    read back the .acl with Control rights)."""
    subject_id = f"pytest-{uuid.uuid4().hex[:12]}"
    acct = _create_account_and_pod(css_base, subject_id)
    pod_url = acct["pod_url"].rstrip("/") + "/"
    access_token, dpop_key = acct["access_token"], acct["dpop_key"]

    # Reuse a real pod's files so consent.jws etc. are genuinely signed,
    # not fixtures invented for this test.
    source_pod = next(PODS_DIR.glob("persona_*"))
    resource_urls = {}
    for fname, ctype in POD_RESOURCES:
        src = source_pod / fname
        if not src.exists():
            continue
        target_url = pod_url + fname
        _put_resource(dpop_key, access_token, target_url, src.read_bytes(), ctype)
        resource_urls[fname] = target_url
    _put_resource(dpop_key, access_token, pod_url + ".acl",
                  _pod_acl_turtle(acct["webid"]), "text/turtle")

    agent_webid = fl_client_agent_webid if fl_client_agent_webid is not None else _fl_client_agent_webid()
    if agent_webid and "data.json" in resource_urls:
        _put_resource(dpop_key, access_token, pod_url + "data.json.acl",
                      _data_json_acl_turtle(acct["webid"], agent_webid), "text/turtle")

    return {**acct, "pod_url": pod_url, "resource_urls": resource_urls,
            "source_pod": source_pod}


@pytest.fixture(scope="module")
def pod():
    return _populate_fresh_subject()


def test_all_pod_resources_are_written(pod):
    for fname, _ in POD_RESOURCES:
        src = pod["source_pod"] / fname
        if src.exists():
            assert fname in pod["resource_urls"]


def test_anonymous_read_succeeds_for_governance_metadata(pod):
    for fname in ("webid.jsonld", "consent.jws", "consent.jsonld", "data.json"):
        url = pod["resource_urls"].get(fname)
        if url is None:
            continue
        r = requests.get(url)
        assert r.status_code == 200, f"anonymous GET {fname} -> {r.status_code}"


def test_anonymous_write_is_blocked(pod):
    r = requests.put(pod["resource_urls"]["webid.jsonld"], data=b"tampered",
                      headers={"Content-Type": "application/ld+json"})
    assert r.status_code == 401


def test_owner_can_still_write_with_valid_dpop(pod):
    """The ACL must not have accidentally locked the owner out — it's
    easy to write an owner-vs-public ACL that only grants Read to the
    owner by mistake."""
    target = pod["resource_urls"]["data.json"]
    body = b'{"partition_index": -1}'
    r = requests.put(target, data=body, headers={
        "Content-Type": "application/json",
        "Authorization": f"DPoP {pod['access_token']}",
        "DPoP": _dpop_proof(pod["dpop_key"], "PUT", target, access_token=pod["access_token"]),
    })
    assert r.status_code in (200, 201, 204, 205)


def test_container_acl_grants_owner_and_public(pod):
    """Reads the real stored container .acl back (with the owner's own
    Control rights) and checks both authorization blocks are present —
    not just that the PUT didn't error."""
    acl_url = pod["pod_url"] + ".acl"
    r = requests.get(acl_url, headers={
        "Authorization": f"DPoP {pod['access_token']}",
        "DPoP": _dpop_proof(pod["dpop_key"], "GET", acl_url, access_token=pod["access_token"]),
    })
    assert r.status_code == 200
    turtle = r.text
    assert f"<{pod['webid']}>" in turtle
    assert "foaf:Agent" in turtle


def test_data_json_acl_names_the_fl_client_agent(pod):
    """data.json's *own* ACL (not the container's — see _pod_acl_turtle's
    docstring for why that distinction is load-bearing) must name the
    FL-client-agent's real grant."""
    agent_webid = _fl_client_agent_webid()
    if not agent_webid:
        pytest.skip("no FL-client-agent identity — run scripts/prepare.py first")
    acl_url = pod["pod_url"] + "data.json.acl"
    r = requests.get(acl_url, headers={
        "Authorization": f"DPoP {pod['access_token']}",
        "DPoP": _dpop_proof(pod["dpop_key"], "GET", acl_url, access_token=pod["access_token"]),
    })
    assert r.status_code == 200
    turtle = r.text
    assert f"<{agent_webid}>" in turtle
    assert "acl:Write" in turtle


def test_cross_idp_write_succeeds_from_a_different_instance():
    """The actual cross-IdP claim, proven for real: provision the
    FL-client-agent's identity on instance 0, provision a *different*
    patient pod on instance 1, and confirm the instance-0-issued token
    is honoured by instance 1 for the one grant that requires it — a
    write to data.json, which (unlike every other resource here) is not
    already public. Anonymous write to the same resource must still
    fail, confirming this isn't just an unprotected endpoint.
    """
    if not _css_reachable(CSS_BASE_2):
        pytest.skip(f"second CSS instance not reachable at {CSS_BASE_2} — "
                    "need the 3-instance docker-compose federation up, "
                    "not just a single instance")
    agent = provision_fl_client_agent(CSS_BASE)
    target_pod = _populate_fresh_subject(CSS_BASE_2, fl_client_agent_webid=agent["webid"])

    original_bytes = requests.get(target_pod["resource_urls"]["data.json"]).content
    result = verify_cross_idp_write(
        agent, target_pod["resource_urls"]["data.json"], original_bytes, "application/json",
    )
    assert result["anonymous_write_status"] == 401
    assert result["agent_write_status"] in (200, 201, 204, 205)
    assert result["ok"] is True


def test_consent_jws_verifies_online_via_manifest(pod, tmp_path):
    """The real fix, exercised for real: the symbolic WebID baked into
    every signed receipt (patient-<id>.css-instance-N.example.org) isn't
    itself dereferenceable — online_resolver_via_manifest is what
    reconciles it with the real CSS-assigned URL this test's own `pod`
    fixture was just provisioned at. This builds a real manifest (the
    shape populate.py itself writes) and calls the real resolver,
    end-to-end against the live server — not a stand-in."""
    from flta_eval.evidence.consent import ConsentVerifier, online_resolver_via_manifest

    manifest_path = tmp_path / "populated_manifest.json"
    manifest_path.write_text(__import__("json").dumps({
        "entries": [{
            "subject_id": pod["source_pod"].name,
            "resources": pod["resource_urls"],
        }],
    }))

    jws = requests.get(pod["resource_urls"]["consent.jws"]).text.strip()
    resolver = online_resolver_via_manifest(PODS_DIR, manifest_path)
    receipt = ConsentVerifier(resolver).verify(jws)
    assert receipt.receipt_id
