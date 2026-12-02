# Solid deployment — Community Solid Server + populate script

This directory deploys the FLTA pod federation against real Solid servers, so the rule engine can be exercised against a live Solid runtime rather than only against in-memory JSON-LD files.

**Why.** The default evaluation (`make eval`) reads pod resources from disk. That tests the rule engine's *file-format fidelity*. The Solid-server deployment additionally tests the runtime path: identity (WebID), authentication (Solid-OIDC + DPoP), access control (WAC), and the linked-data resource layout — exactly the Solid-specific properties the paper claims as substrate-level value.

## What this directory provides

- [`docker-compose.yml`](docker-compose.yml) — runs three Community Solid Server (CSS) reference-implementation [Verborgh et al.; W3C Solid Project] containers, one per silo, at `http://localhost:3000`, `:3001`, `:3002`. Pinned to `platform: linux/amd64` — the `7.1.x` image series has no published arm64 manifest, so this is required on Apple Silicon (runs under Rosetta emulation; confirmed working, just slower than native). `css-1` and `css-2` run with `network_mode: "service:css-0"` — they share `css-0`'s network namespace rather than each getting their own. This is required, not cosmetic: CSS rejects any request whose Host header doesn't match its configured `--baseUrl`, and separately rejects any WebID claim over plain HTTP unless the host is *literally* `localhost` — both confirmed directly against the server logs. A shared network namespace is the only way `localhost:PORT` genuinely means the same thing to the host and to every instance, including each *other* instance, which cross-IdP federation (below) depends on.
- [`css-config/dynamic-pods.json`](css-config/dynamic-pods.json) — CSS configuration enabling dynamic pod provisioning, WAC, file-backed storage, OIDC.
- [`populate.py`](populate.py) — for each pod under `pods/persona_*`: creates a CSS account + pod, exchanges client credentials for a DPoP-bound OIDC access token, PUTs the eight metadata resources (WebID, public key, consent receipt + JWS, withdrawal/jurisdiction/participation records, data pointer), then PUTs a container `.acl` (owner full control, public read-only) and a *separate*, self-sufficient `data.json.acl` naming the FL-client-agent's real, cross-instance identity with a Write grant. It also provisions that agent identity itself (`provision_fl_client_agent`, on the first `--css-instances` entry) and, when 2+ instances are given, proves the cross-IdP claim live: the agent's home-issued token is used to write a pod's `data.json` on a *different* instance, recorded in the output manifest's `cross_idp_check`.

## Run

```bash
cd solid_deploy

# Start all three CSS instances
docker compose up -d                 # ~15-20s to ready (longer under Rosetta)

# Populate the federation (small smoke test first)
python populate.py --css-instances http://localhost:3000 http://localhost:3001 http://localhost:3002 --limit 6

# Full federation (500 pods across 3 instances)
python populate.py --css-instances http://localhost:3000 http://localhost:3001 http://localhost:3002

# Stop and clean up
docker compose down -v
```

After `populate.py` finishes, `populated_manifest.json` maps each `subject_id` to its WebID, pod URL, and per-resource URL, plus (with 2+ instances) a `cross_idp_check` result. A future evaluation iteration will run the rule engine via these URLs (`load_pod_via_solid` would replace the on-disk `load_pod`); the test of *runtime* fidelity then becomes meaningful.

No `/etc/hosts` entry or custom hostname is needed — an earlier attempt at the cross-IdP fix tried a shared hostname (`solid-federation.local`) via `/etc/hosts` before discovering CSS also rejects non-`localhost` WebIDs over plain HTTP regardless of DNS; the `network_mode: service:css-0` sharing in `docker-compose.yml` supersedes that approach entirely. If you added that line while following along, it's harmless to leave or remove.

### Verify a receipt against the live deployment

```bash
# Anonymous read — proves the public-read ACL is actually set
curl http://localhost:3000/persona_pos_000/consent.jws

# Cryptographic verification, offline (reads pods/persona_*/webid.jsonld from disk)
python -m flta_eval.evidence.verify_consent pods/persona_pos_000/consent.jws

# Cryptographic verification, online (resolves the real CSS-assigned WebID URL
# via populated_manifest.json, then GETs it live — requires populate.py to
# have provisioned this subject already)
python -m flta_eval.evidence.verify_consent pods/persona_pos_000/consent.jws --online
```

### Run the test suite

```bash
# Pure unit tests — no Docker needed
python -m pytest flta_eval/evidence/tests/ flta_eval/tests/ -v

# Dashboard backend, including the Governance tab's endpoints
cd dashboard/backend && FLTA_REPO=$(cd ../.. && pwd) python -m pytest tests/ -v

# Live integration tests — needs `docker compose up -d` first; auto-skips otherwise
cd ../.. && python -m pytest solid_deploy/test_live_deployment.py -v
```

## What this exercises end-to-end

| Solid property | Path |
|---|---|
| WebID identity | Account creation per pod; a distinct WebID + Ed25519 keypair per patient, plus a separate one for the FL-client-agent, provisioned fresh each run (`provision_fl_client_agent`) |
| Solid-OIDC + DPoP | Client-credentials grant exchanged for a DPoP-bound access token (`populate.py`); every resource write proves possession of that token's key |
| Linked Data Platform (LDP) | The PUT operations creating per-resource URLs |
| Web Access Control (WAC) | A container `.acl` per pod (owner Read/Write/Control, everyone else Read-only) plus a *separate*, self-sufficient `data.json.acl` naming the FL-client-agent's Write grant — verified via anonymous `curl` (reads succeed, anonymous writes get 401) and by reading both files back with the owner's own Control rights (`solid_deploy/test_live_deployment.py`) |
| **Cross-IdP federation** | `verify_cross_idp_write` proves it live: a DPoP-bound access token issued by one CSS instance (the agent's home IdP) is authenticated *and* authorized by a *different* instance for a resource it never issued — confirmed in the target instance's own logs ("Verified WebID via DPoP-bound access token... issuer: http://localhost:3000/") and in `populated_manifest.json`'s `cross_idp_check`. Needs 2+ `--css-instances`. |
| Signed consent receipts | Real Ed25519-signed JWS per patient, independently verifiable — not mocked |
| Online verification | `verify_consent.py --online` resolves the symbolic WebID baked into each receipt to the real, live CSS-assigned URL via `populated_manifest.json`, then verifies against what the server actually serves — not just what's on disk |
| Governance gate | `SOLID-SCOPE-001` (`flta_eval/rules.py`) compares each subject's signed `consent.scope` against what the card's declared architecture needs, and excludes the subject on a mismatch — the Governance tab in the dashboard lets you explore this interactively |

## What it does NOT exercise

- **Separate identity providers.** The 3 instances now genuinely cross-authenticate (see above), but they're still 3 copies of the same CSS image/config, not 3 *different* IdP implementations. Real federated-identity diversity (e.g. a non-CSS Solid-OIDC provider) is untested.
- **Performance.** This is for *behavioural* fidelity, not throughput — DPoP token exchange adds a real round trip per pod.
- **A scope-vs-architecture check for primitives other than FL.** `REQUIRED_SCOPE_BY_PRIMITIVE` in `flta_eval/rules.py` only maps `FL`→`read:imaging-slice` today — deliberately a starter set, not a catalogue-wide mapping.

## When to run it

The on-disk evaluation (`make eval`) is sufficient for SQ-1, SQ-2, SQ-3, SQ-5 as published. The Solid deployment is needed:

- For demos that benefit from showing the real-runtime path (e.g. to Solid-specialist reviewers) — see the dashboard's Governance tab.
- For anyone who asks "does this actually work against a Solid server, or just on disk?" — the answer is: yes, here's the recipe, and here's exactly what it doesn't cover yet.
- For the next iteration's notebook that runs the rule engine against the live CSS via HTTP rather than against on-disk files.
