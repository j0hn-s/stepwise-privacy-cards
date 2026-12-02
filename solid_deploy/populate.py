#!/usr/bin/env python3
"""Populate a fleet of Community Solid Server (CSS) instances with the FLTA
pod federation, routing each pod to the CSS instance recorded in its
`_pod.json` `instance_index` field.

With 2+ --css-instances, first provisions a real, CSS-hosted identity
for the FL-client-agent on the first instance (its "home" IdP) — see
provision_fl_client_agent(). Then, for each pod under `pods/persona_*`:
  1. Reads `instance_index` from `_pod.json` (set by scripts/prepare.py).
  2. Connects to the corresponding CSS instance (--css-1, --css-2, ...).
  3. Creates a CSS account + pod for the subject.
  4. PUTs the metadata resources — `consent.jws`, `consent.jsonld`,
     `withdrawal.jsonld`, `jurisdiction.jsonld`, `participation.jsonld`,
     `data.json`, and the patient's `webid.jsonld` and `public_key.ed25519`.
  5. Sets WAC: owner full control + public read-only on the container,
     plus a dedicated `data.json.acl` naming the FL-client-agent's real
     identity with a Write grant.
Finally, proves cross-IdP trust is real rather than asserted: writes a
pod's data.json on a *different* instance than the agent's home IdP,
using the home-issued DPoP token — see verify_cross_idp_write().

Each pod's consent.jws is genuinely signed by the patient's Ed25519 key
(see scripts/prepare.py and flta_eval/evidence). Verification can be run
end-to-end via `python -m flta_eval.evidence.verify_consent --online`
against the live CSS — the verifier resolves the real, CSS-assigned
WebID URL via populated_manifest.json and confirms the signature
against the WebID document hosted on the pod.

Output: `solid_deploy/populated_manifest.json` mapping subject_id →
{webid, css_instance_url, pod_url, resource_urls}, plus a top-level
`cross_idp_check` result when 2+ instances were given.

Usage:

    # Single instance (paper baseline)
    docker compose up -d
    python solid_deploy/populate.py --css-instances http://localhost:3000

    # Three-instance federation (paper SQ-2 headline)
    docker compose up -d
    python solid_deploy/populate.py \\
        --css-instances http://localhost:3000 http://localhost:3001 http://localhost:3002

    # Smoke test: first 20 pods
    python solid_deploy/populate.py --css-instances http://localhost:3000 --limit 20
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import secrets
import sys
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

try:
    import requests
except ImportError:
    print("This script requires `requests`. Install with: pip install requests",
          file=sys.stderr)
    sys.exit(2)

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature


HERE = Path(__file__).resolve().parent
EVAL_DIR = HERE.parent
PODS_DIR = EVAL_DIR / "pods"


# Resources we PUT into the pod, in this order. Order matters: the WebID
# document goes first so signature verifiers can resolve immediately;
# consent.jws follows (it depends on the WebID document).
POD_RESOURCES: list[tuple[str, str]] = [
    ("webid.jsonld", "application/ld+json"),
    ("public_key.ed25519", "application/x-pem-file"),
    ("consent.jsonld", "application/ld+json"),
    ("consent.jws", "application/jose"),
    ("withdrawal.jsonld", "application/ld+json"),
    ("jurisdiction.jsonld", "application/ld+json"),
    ("participation.jsonld", "application/ld+json"),
    ("data.json", "application/json"),
]


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _jwk_public(private_key: ec.EllipticCurvePrivateKey) -> dict[str, str]:
    numbers = private_key.public_key().public_numbers()
    return {
        "kty": "EC",
        "crv": "P-256",
        "x": _b64url(numbers.x.to_bytes(32, "big")),
        "y": _b64url(numbers.y.to_bytes(32, "big")),
    }


def _dpop_proof(private_key: ec.EllipticCurvePrivateKey, method: str, url: str,
                 access_token: str | None = None) -> str:
    """Build a DPoP proof JWT (RFC 9449) for one HTTP request.

    CSS's `ldp/authentication/dpop-bearer.json` handler is the only
    authenticator wired into both this deployment's config and CSS's own
    stock `config/default.json` — there is no cookie-based path to writing
    pod resources. `ath` (the access-token hash) is required once a token
    exists, i.e. for resource requests but not for the initial token
    request itself.
    """
    header = {"typ": "dpop+jwt", "alg": "ES256", "jwk": _jwk_public(private_key)}
    payload = {
        "jti": str(uuid.uuid4()),
        "htm": method,
        "htu": url,
        "iat": int(time.time()),
    }
    if access_token is not None:
        payload["ath"] = _b64url(hashlib.sha256(access_token.encode()).digest())

    signing_input = (
        _b64url(json.dumps(header, separators=(",", ":")).encode())
        + "."
        + _b64url(json.dumps(payload, separators=(",", ":")).encode())
    )
    der_sig = private_key.sign(signing_input.encode(), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der_sig)
    raw_sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return f"{signing_input}.{_b64url(raw_sig)}"


def _get_access_token(base_url: str, session: requests.Session,
                       webid: str, client_credentials_url: str
                       ) -> tuple[str, ec.EllipticCurvePrivateKey]:
    """Exchange a client-credentials grant for a DPoP-bound access token.

    See https://communitysolidserver.github.io/CommunitySolidServer/7.x/usage/client-credentials/
    CSS's docs say the account identity can be presented as *either* the
    `css-account` cookie *or* an `Authorization: CSS-Account-Token` header —
    sending both at once (easy to do by accident with a `requests.Session`,
    which already attaches the cookie) throws a 500
    ("Multiple results for ...accountCookie"), confirmed directly against
    this server. The session's cookie alone is sufficient since every
    earlier step in this flow already authenticates the same way.
    """
    cred = session.post(client_credentials_url, json={
        "name": "populate-script",
        "webId": webid,
    })
    cred.raise_for_status()
    client = cred.json()

    oidc_config = requests.get(urljoin(base_url, "/.well-known/openid-configuration"))
    oidc_config.raise_for_status()
    token_endpoint = oidc_config.json()["token_endpoint"]

    dpop_key = ec.generate_private_key(ec.SECP256R1())
    basic = base64.b64encode(f"{client['id']}:{client['secret']}".encode()).decode()

    token_resp = requests.post(
        token_endpoint,
        headers={
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
            "DPoP": _dpop_proof(dpop_key, "POST", token_endpoint),
        },
        data={"grant_type": "client_credentials", "scope": "webid"},
    )
    token_resp.raise_for_status()
    access_token = token_resp.json()["access_token"]
    return access_token, dpop_key


def _wait_for_css(base_url: str, timeout_s: int = 60) -> None:
    """Block until CSS responds on its OIDC discovery endpoint."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            r = requests.get(urljoin(base_url, "/.well-known/openid-configuration"),
                             timeout=2)
            if r.status_code == 200:
                return
        except requests.RequestException:
            pass
        time.sleep(1)
    raise RuntimeError(f"CSS at {base_url} did not become ready within {timeout_s}s")


def _create_account_and_pod(base_url: str, subject_id: str) -> dict[str, Any]:
    """Provision an account + pod on a CSS instance.

    CSS account API: see
    https://communitysolidserver.github.io/CommunitySolidServer/7.x/usage/account/json-api/

    The initial POST to /.account/account/ only returns the generic,
    pre-authentication controls (login/forgot/reset) — the account-specific
    controls (password.create, account.pod) only appear once you GET
    /.account/ with the session cookie attached. Verified directly against
    CSS 7.1.7's stock config/default.json, not just this project's config.
    """
    s = requests.Session()
    create = s.post(urljoin(base_url, "/.account/account/"), json={})
    create.raise_for_status()

    account = s.get(urljoin(base_url, "/.account/"))
    account.raise_for_status()
    controls = account.json()["controls"]

    password_url = controls["password"]["create"]
    password = secrets.token_urlsafe(16)
    s.post(password_url, json={
        "email": f"{subject_id}@example.org",
        "password": password,
    }).raise_for_status()

    login_url = controls["password"]["login"]
    s.post(login_url, json={
        "email": f"{subject_id}@example.org",
        "password": password,
    }).raise_for_status()

    refreshed = s.get(urljoin(base_url, "/.account/"))
    refreshed.raise_for_status()
    pod_create_url = refreshed.json()["controls"]["account"]["pod"]
    # "settings.template" is required by CSS's TemplatedPodGenerator and must
    # name a file under templates/config/ — "filesystem.json" matches this
    # deployment's file-backed storage (config/storage/backend/file.json).
    r = s.post(pod_create_url, json={
        "name": subject_id,
        "settings": {"template": "filesystem.json"},
    })
    r.raise_for_status()
    pod_info = r.json()

    # Writing the pod's actual resources needs a DPoP-bound OIDC access
    # token — the account-management cookie above only authenticates the
    # /.account/ control API. WAC's authorizer only recognises the
    # dpop-bearer authenticator (confirmed against CSS's own stock
    # config/default.json, not just this project's custom config), so
    # there is no cookie-based path to an LDP resource. See
    # _get_access_token for the client-credentials + DPoP exchange.
    refreshed2 = s.get(urljoin(base_url, "/.account/"))
    refreshed2.raise_for_status()
    client_credentials_url = refreshed2.json()["controls"]["account"]["clientCredentials"]
    access_token, dpop_key = _get_access_token(
        base_url, s, pod_info["webId"], client_credentials_url,
    )

    return {
        "subject_id": subject_id,
        "webid": pod_info["webId"],
        "pod_url": pod_info["pod"],
        "access_token": access_token,
        "dpop_key": dpop_key,
    }


def _put_resource(dpop_key: ec.EllipticCurvePrivateKey, access_token: str,
                   target: str, body: bytes, content_type: str) -> None:
    r = requests.put(target, data=body, headers={
        "Content-Type": content_type,
        "Authorization": f"DPoP {access_token}",
        "DPoP": _dpop_proof(dpop_key, "PUT", target, access_token=access_token),
    })
    if r.status_code not in (200, 201, 204, 205):
        raise RuntimeError(f"PUT {target} → {r.status_code}: {r.text[:200]}")


def _fl_client_agent_webid() -> str | None:
    """Read the FL-client-agent's *symbolic* WebID generated by
    scripts/prepare.py — a stable, deterministic identifier with no live
    server behind it. Fine for offline/documentation purposes; NOT usable
    for real cross-instance authentication, because WAC authorization
    only needs this string to *compare* against (acl:agent matching),
    not to dereference. See provision_fl_client_agent() for the identity
    actually used to prove cross-IdP trust, which must be real.

    Returns None if prepare.py hasn't been run since this identity was
    added — makes this additive rather than a hard dependency.
    """
    path = EVAL_DIR / "solid_deploy" / "fl_client_agent" / "webid.jsonld"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))["@id"]


def provision_fl_client_agent(home_instance_url: str) -> dict[str, Any]:
    """Create a REAL, CSS-hosted account + WebID for the FL-client-agent
    on one CSS instance (its "home" identity provider), distinct from
    the symbolic one above.

    This is what makes cross-IdP federation real rather than asserted:
    CSS's own client-credentials endpoint rejects binding a token to any
    webId the account doesn't own ("WebID does not belong to this
    account") and its account-linking flow requires writing a
    verification token *into* the WebID document to prove ownership —
    confirmed directly against the live server, not assumed from docs.
    A symbolic, non-resolvable WebID can satisfy neither, so it cannot
    hold a real access token. This function gives the agent a genuine
    identity instead: an account + pod on `home_instance_url`, exactly
    like any patient's, whose resulting WebID and access token are then
    used — unmodified — against pods hosted on the *other* CSS instances.
    """
    subject_id = f"fl-client-agent-{secrets.token_hex(6)}"
    acct = _create_account_and_pod(home_instance_url, subject_id)
    return {
        "webid": acct["webid"],
        "home_instance": home_instance_url,
        "access_token": acct["access_token"],
        "dpop_key": acct["dpop_key"],
    }


def _pod_acl_turtle(owner_webid: str) -> bytes:
    """Owner keeps full control; everyone else gets read-only.

    Every resource populate_pod writes is governance metadata (consent,
    WebID, jurisdiction, participation log, a data-partition pointer) —
    never the raw patient record, which this project never puts in the
    pod at all. Public read is therefore safe, and is also required: the
    project's own evidence spec (docs/specifications/EVIDENCE_SCAFFOLDING.md
    §1) states every evidence claim "must be cryptographically verifiable
    by an independent reviewer with no privileged access to the
    deployment" — that's not true until this ACL exists, since CSS's
    pod-creation default leaves everything but /profile/card owner-only.

    data.json's own, separate ACL (see _data_json_acl_turtle) is where
    the FL-client-agent's grant lives — NOT here. Confirmed directly
    against the live server: a bare acl:accessTo naming a specific child
    resource, declared inside the *container's* .acl, is simply never
    consulted by CSS's WebAclReader for that child — only acl:default
    (inherited) authorizations from an ancestor are. A resource gets its
    container's inherited defaults *or* its own dedicated .acl, not a
    mix of "inherited defaults plus one extra accessTo rule picked out
    of the container's file" — so data.json needs a complete, self-
    sufficient ACL of its own the moment it needs any rule this one
    doesn't already express.
    """
    return f"""\
@prefix acl: <http://www.w3.org/ns/auth/acl#>.
@prefix foaf: <http://xmlns.com/foaf/0.1/>.

<#owner>
    a acl:Authorization;
    acl:agent <{owner_webid}>;
    acl:accessTo <./>;
    acl:default <./>;
    acl:mode acl:Read, acl:Write, acl:Control.

<#public>
    a acl:Authorization;
    acl:agentClass foaf:Agent;
    acl:accessTo <./>;
    acl:default <./>;
    acl:mode acl:Read.
""".encode()


def _data_json_acl_turtle(owner_webid: str, fl_client_agent_webid: str) -> bytes:
    """A dedicated, self-sufficient ACL for data.json alone, naming the
    FL-client-agent's real grant — see _pod_acl_turtle's docstring for
    why this can't just be a block inside the container's .acl.

    Because a resource with its own .acl uses *only* that file (the
    container's acl:default no longer applies once this exists), this
    has to independently repeat the owner/public grants _pod_acl_turtle
    already gives everything else, scoped to data.json specifically,
    not just add the agent's.

    Write, not Read: data.json is already covered by the container's
    public Read grant, so a *read* grant here would prove nothing a
    cross-IdP check couldn't already get for free anonymously. Write
    isolates the claim that actually matters — a DPoP-bound token issued
    by a different CSS instance (the agent's home IdP) is honoured here,
    not merely that the resource happens to be public. This is what
    makes "the FL client agent is a separate principal that the WAC rule
    grants read access to" — claimed in solid_deploy/README.md — an
    actual referent rather than an assertion; see verify_cross_idp_write.
    """
    return f"""\
@prefix acl: <http://www.w3.org/ns/auth/acl#>.
@prefix foaf: <http://xmlns.com/foaf/0.1/>.

<#owner>
    a acl:Authorization;
    acl:agent <{owner_webid}>;
    acl:accessTo <./data.json>;
    acl:mode acl:Read, acl:Write, acl:Control.

<#public>
    a acl:Authorization;
    acl:agentClass foaf:Agent;
    acl:accessTo <./data.json>;
    acl:mode acl:Read.

<#fl-client-agent>
    a acl:Authorization;
    acl:agent <{fl_client_agent_webid}>;
    acl:accessTo <./data.json>;
    acl:mode acl:Write.
""".encode()


def populate_pod(css_base_url: str, pod_dir: Path,
                  fl_client_agent_webid: str | None = None) -> dict[str, Any]:
    """Provision one pod on one CSS instance.

    `fl_client_agent_webid` should be the agent's *real* identity from
    provision_fl_client_agent() when proving cross-IdP trust; it falls
    back to the symbolic, file-based one otherwise so ad-hoc single-pod
    calls (tests, demos) still get a non-empty ACL grant.
    """
    subject_id = pod_dir.name
    acct = _create_account_and_pod(css_base_url, subject_id)
    pod_url = acct["pod_url"].rstrip("/") + "/"
    access_token = acct["access_token"]
    dpop_key = acct["dpop_key"]

    resource_urls: dict[str, str] = {}
    for fname, ctype in POD_RESOURCES:
        src = pod_dir / fname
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

    return {
        "subject_id": subject_id,
        "webid": acct["webid"],
        "css_instance": css_base_url,
        "pod_url": pod_url,
        "resources": resource_urls,
    }


def _instance_index(pod_dir: Path) -> int:
    """Read the pre-recorded CSS-instance assignment for a pod."""
    pod_meta_path = pod_dir / "_pod.json"
    if not pod_meta_path.exists():
        return 0
    return int(json.loads(pod_meta_path.read_text())["instance_index"])


def verify_cross_idp_write(agent: dict[str, Any], target_resource_url: str,
                            body: bytes, content_type: str) -> dict[str, Any]:
    """Prove the agent's home-instance-issued token is honoured as a
    *write* grant by a different CSS instance — the actual cross-IdP
    claim. A read would prove nothing here, since every resource this
    project writes is already public (see _pod_acl_turtle); write is
    never covered by the public grant, so success here can only come
    from the foreign-issued token being both authenticated and matched
    against the agent-specific acl:agent grant. Also probes the
    anonymous case for contrast — same resource, no token — which must
    fail, confirming the write isn't simply unprotected.

    Returns a result dict rather than raising, so main() can record a
    failure in the manifest instead of aborting the whole run.
    """
    anon = requests.put(target_resource_url, data=body,
                         headers={"Content-Type": content_type})
    authed = requests.put(target_resource_url, data=body, headers={
        "Content-Type": content_type,
        "Authorization": f"DPoP {agent['access_token']}",
        "DPoP": _dpop_proof(agent["dpop_key"], "PUT", target_resource_url,
                             access_token=agent["access_token"]),
    })
    return {
        "agent_webid": agent["webid"],
        "agent_home_instance": agent["home_instance"],
        "target_resource": target_resource_url,
        "anonymous_write_status": anon.status_code,
        "agent_write_status": authed.status_code,
        "ok": anon.status_code == 401 and authed.status_code in (200, 201, 204, 205),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--css-instances",
        nargs="+",
        default=["http://localhost:3000"],
        help="One or more CSS base URLs. Pod assignment follows the "
             "instance_index recorded by scripts/prepare.py; instance i "
             "maps to the i-th URL in this list.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional: limit to first N pods (smoke tests).",
    )
    parser.add_argument(
        "--out",
        default=str(HERE / "populated_manifest.json"),
        help="Output manifest path.",
    )
    args = parser.parse_args()

    css_instances: list[str] = args.css_instances
    print(f"[populate] CSS instances ({len(css_instances)}): "
          + ", ".join(css_instances))

    for url in css_instances:
        _wait_for_css(url)
    print("[populate] all CSS instances are ready")

    agent = None
    if len(css_instances) >= 2:
        # Only meaningful with 2+ instances — one real IdP, and at least
        # one *other* instance to prove it's trusted on. With a single
        # instance there's no cross-server boundary to cross.
        print(f"[populate] provisioning FL-client-agent identity on {css_instances[0]} (home IdP)")
        agent = provision_fl_client_agent(css_instances[0])
        print(f"  - agent WebID: {agent['webid']}")

    pod_dirs = sorted(d for d in PODS_DIR.glob("persona_*") if d.is_dir())
    if args.limit:
        pod_dirs = pod_dirs[: args.limit]
    print(f"[populate] {len(pod_dirs)} pods to populate")

    # Tally per-instance assignment and skip any pod whose instance is out
    # of range for the provided CSS instances. This lets the same federation
    # be populated at varying instance counts without re-running prepare.py.
    out_of_range: list[str] = []
    entries: list[dict] = []
    instance_counts: dict[int, int] = {i: 0 for i in range(len(css_instances))}

    agent_webid = agent["webid"] if agent else None
    for i, pod_dir in enumerate(pod_dirs):
        idx = _instance_index(pod_dir)
        if idx >= len(css_instances):
            out_of_range.append(pod_dir.name)
            continue
        target_css = css_instances[idx]
        try:
            entry = populate_pod(target_css, pod_dir, fl_client_agent_webid=agent_webid)
            entry["instance_index"] = idx
            entries.append(entry)
            instance_counts[idx] += 1
            if (i + 1) % 25 == 0:
                print(f"  populated {i + 1}/{len(pod_dirs)} "
                      f"(per-instance counts so far: {instance_counts})")
        except Exception as e:
            print(f"  FAIL {pod_dir.name} (instance {idx}, {target_css}): {e}",
                  file=sys.stderr)
            entries.append({"subject_id": pod_dir.name, "error": str(e),
                            "css_instance": target_css})

    n_succeeded = sum(1 for e in entries if "error" not in e)
    manifest = {
        "version": 2,
        "css_instances": css_instances,
        "n_pods_provisioned": n_succeeded,
        "n_pods_failed": len(entries) - n_succeeded,
        "n_pods_skipped_out_of_range": len(out_of_range),
        "per_instance_counts": instance_counts,
        "entries": entries,
    }
    if out_of_range:
        manifest["skipped_out_of_range_subjects"] = out_of_range[:25]

    if agent is not None:
        # Prove the claim, don't just assert it: find a pod hosted on an
        # instance OTHER than the agent's home, and write its data.json
        # (same bytes — non-destructive) using the home-issued token.
        # Recorded in the manifest either way.
        foreign_entry = next(
            (e for e in entries
             if "error" not in e and e["css_instance"] != agent["home_instance"]
             and "data.json" in e.get("resources", {})),
            None,
        )
        if foreign_entry is not None:
            data_url = foreign_entry["resources"]["data.json"]
            original_bytes = requests.get(data_url).content
            check = verify_cross_idp_write(agent, data_url, original_bytes, "application/json")
            manifest["cross_idp_check"] = check
            status = "OK" if check["ok"] else (
                f"FAILED (anon={check['anonymous_write_status']}, "
                f"agent={check['agent_write_status']})"
            )
            print(f"[populate] cross-IdP check: agent@{agent['home_instance']} "
                  f"writing {foreign_entry['subject_id']}@{foreign_entry['css_instance']} -> {status}")
        else:
            print("[populate] cross-IdP check skipped: no pod populated on a "
                  "non-home instance to test against", file=sys.stderr)

    Path(args.out).write_text(json.dumps(manifest, indent=2, sort_keys=True))
    print(f"[populate] wrote {args.out}")
    print(f"[populate] per-instance counts: {instance_counts}")
    if out_of_range:
        print(f"[populate] {len(out_of_range)} pods skipped (their "
              f"instance_index >= {len(css_instances)}); re-run prepare.py "
              f"with --n-instances {len(css_instances)} to align.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
