# Evidence scaffolding specification

A specification for the cryptographic evidence infrastructure the harness produces and the rule engine reads (via the schema 2.0 `evidence_class` enum). This document is the engineering counterpart to the paper's evidence-limitations discussion (§VII) and to `docs/EVIDENCE_LIMITS.md` (the conceptual treatment of Naman Goel's tamper-evidence concern).

The directive is: **legitimate implementation, not mocked**. Every evidence claim made on the card must be cryptographically verifiable by an independent reviewer with no privileged access to the deployment.

## 1. What the harness must produce

Three classes of evidence, each tied to a specific point on the schema 2.0 `evidence_class` hierarchy:

| Evidence | evidence_class | Produced by | Verifiable by |
|---|---|---|---|
| **Signed consent receipt** per patient pod | `signed-record` | Patient's WebID key | Independent verifier with the patient's public key |
| **Per-round coordinator commitment** | `hash-chain-committed` | Coordinator's key, anchored to a local append-only log | Independent verifier walking the chain end-to-end |
| **Reproducible result record** (already implemented in `flta_eval/audit.py`) | `reproducible-record` | The harness's audit-trail discipline | Anyone re-running the harness with the same config |

The CPSIoTSec 2026 submission's evidence-limits discussion is honest about what these *do* and *do not* provide. The signed consent receipt and the hash-chain commitment together address the bulk of Naman's concern; they do not provide a neutral third-party witness or court-admissible notarisation. Future-work directions (Verifiable-Credentials envelopes, neutral witness service) are documented in `docs/EVIDENCE_LIMITS.md` and cited but not implemented.

## 2. Cryptographic choices

### 2.1 Signing primitive

**Ed25519 across the board.** Rationale:

- It is the modern default for Solid / WebID workflows (Solid CG's WebID-DPoP draft specifies Ed25519 as one of the two recommended algorithms; the other is ES256).
- Fast verification — reviewer reproduction is bounded by Python startup, not by crypto.
- Small key/signature sizes keep the on-disk evidence compact.
- Single algorithm everywhere reduces the surface a reviewer has to validate.

Implementation: the harness uses `cryptography` (pyca/cryptography) for low-level Ed25519 operations, and `authlib` for the JWS encoding (JOSE-compatible signatures over JSON payloads).

### 2.2 Key generation and storage

For the CPSIoTSec experiments, all patient keys and the coordinator key are generated at `make prepare` time and stored under `pods/persona_*/private_key.ed25519` and `solid_deploy/coordinator_key.ed25519`. **These are simulated patients**; the keys are project-scoped and not security-sensitive. We are explicit about this in the spec because a real deployment would have to source patient keys from the patients themselves — the simulation is faithful to the protocol semantics but not to the key-management threat model.

Public keys are exposed via WebID documents at `pods/persona_*/webid.jsonld`. The verifier reads the public key from the WebID document, not from the private key on disk.

### 2.3 Hash-chain format

A simple linked list. Each block:

```json
{
  "round": 12,
  "timestamp_utc": "2026-06-03T14:25:00Z",
  "model_sha256": "5e884898da28047151d0e56f8dc62927...",
  "participants_sha256": "8c7dd922ad47494fc02c388e12c00eac...",
  "prev_block_sha256": "0000000000000000...",
  "block_sha256": "<self-hash, computed over the other fields>",
  "coordinator_signature": "<Ed25519 JWS over block_sha256>"
}
```

**Block file convention.** One block per file under `results/hashchain/round_${N}.json`, JSON Lines for easy traversal. Filenames carry the round number for human inspection.

**Verification protocol** (implemented in `flta_eval/evidence/verify_chain.py`):
1. Walk blocks in round order.
2. For each block, recompute `block_sha256` from the canonical-JSON of the other fields and confirm it matches.
3. Confirm `prev_block_sha256` matches the previous block's `block_sha256`.
4. Verify `coordinator_signature` against the published coordinator public key.

A reviewer running `python -m flta_eval.evidence.verify_chain results/hashchain/` either gets `OK <N> blocks verified` or a specific failure message naming the first inconsistent block. We do not anchor the chain to any external ledger — that would be `evidence_class: notarised`, which is named in the paper as future work but not implemented.

## 3. Module layout

```
flta_eval/evidence/
├── __init__.py
├── keys.py             Ed25519 key generation, loading, WebID document scaffolding
├── consent.py          Sign + verify a consent receipt as a JWS
├── hashchain.py        Build + verify the coordinator-side hash chain
├── verify_chain.py     CLI: walk a chain end-to-end and report
├── verify_consent.py   CLI: verify a single consent JWS against its WebID
└── tests/
    ├── test_consent.py
    ├── test_hashchain.py
    └── test_keys.py
```

The CLIs return non-zero exit codes on verification failure so they integrate with `make eval` as preconditions.

## 4. Test discipline

Per the user's directive (Q6: clean testable code, functional/unit test cases, class-based views where possible):

- **`test_keys.py`** — Ed25519 key round-trip; WebID document parses and contains the right key.
- **`test_consent.py`** — golden-input round-trip; a valid JWS verifies; a JWS with a tampered payload fails verification; a JWS signed by an unrelated key fails verification.
- **`test_hashchain.py`** — three-block chain round-trip; tampered middle block detected; missing block detected; signature-invalidated block detected; out-of-order blocks detected.

Tests run under `pytest flta_eval/evidence/tests/` and are part of `make test` (alongside the existing harness tests).

## 5. Class-based view of the API

```python
# flta_eval/evidence/consent.py

@dataclass(frozen=True)
class ConsentReceipt:
    patient_webid: str          # e.g. "did:web:patient-001.css-instance-1.example.org"
    purpose: str                # e.g. "FL training for BloodMNIST classification model v3"
    granted_at: str             # ISO-8601 UTC
    expires_at: str | None      # ISO-8601 UTC or None for unbounded
    scope: list[str]            # e.g. ["read:imaging-slice", "participation-log:append-only"]


class ConsentSigner:
    """Signs ConsentReceipt instances as JWS using the patient's Ed25519 key."""
    def __init__(self, private_key_path: Path, webid: str): ...
    def sign(self, receipt: ConsentReceipt) -> str: ...


class ConsentVerifier:
    """Verifies a JWS-encoded consent receipt against the WebID public key."""
    def __init__(self, webid_resolver: Callable[[str], dict]): ...
    def verify(self, jws: str) -> ConsentReceipt: ...  # raises on failure


# flta_eval/evidence/hashchain.py

@dataclass(frozen=True)
class ChainBlock:
    round: int
    timestamp_utc: str
    model_sha256: str
    participants_sha256: str
    prev_block_sha256: str
    block_sha256: str
    coordinator_signature: str


class HashChainAppender:
    """Coordinator-side: builds a new block, signs it, writes to disk."""
    def __init__(self, chain_dir: Path, coordinator_key_path: Path): ...
    def append(self, round: int, model: np.ndarray, participants: list[str]) -> ChainBlock: ...


class HashChainVerifier:
    """Reviewer-side: walks a chain directory and confirms integrity end-to-end."""
    def __init__(self, chain_dir: Path, coordinator_pubkey_path: Path): ...
    def verify_all(self) -> tuple[bool, list[str]]: ...   # (ok, error_messages)
```

The CLIs are thin wrappers around these classes.

## 6. What this *does not* provide (named in §VII of the paper)

To pre-empt reviewer over-reading:

- **No neutral third-party witness.** Both the consent receipt and the hash chain are signed by parties with a stake in the outcome. A patient could revoke and re-sign their consent retroactively (the WebID document would have to advertise the new key); the coordinator could rewrite the hash chain wholesale if it controlled the storage. The protections we offer are non-repudiation against accidental change and against unilateral tampering at any single point, not against coordinated retroactive rewriting.
- **No court-admissible notarisation.** A court would expect an external timestamping authority. Future work in §VII names this as the `evidence_class: notarised` extension.
- **No fancy aggregation.** The hash chain is a linked list, not a Merkle tree. A Merkle tree is the right shape for verifying inclusion at large scale; at 20 rounds × 5 instances × 500 patients, a linked list is adequate and substantially easier to verify by hand.
- **No revocation list.** A patient revoking consent does not retroactively invalidate the past consent receipt; it only prevents future rounds from being signed. Past evidence is preserved as a historical record.

This is the right trade-off for a CPSIoTSec submission. A production deployment would require more, and we say so.

## 7. Design decisions (with reasoning)

The choices below were settled in consultation with the project lead. Each is implemented as specified; reasoning is recorded so a later contributor or reviewer can audit the decision.

### Q-EVID-1: WebID resolution — both offline and online

The verifier supports two resolution modes:

- **Offline (default)** — reads the WebID document from `pods/persona_*/webid.jsonld` directly on disk. Used by `make test` and any CI-style reproduction where the live CSS instances are not running. This is the mode an independent reviewer with a fresh clone of the repository can run without any AWS or Docker dependencies.
- **Online** — resolves the WebID through HTTP against the running CSS instance at the URL recorded in the WebID document's `@id`. Used by the dashboard and the cross-IdP federation experiment where the full Solid stack is up.

Both modes call the same underlying verifier with a different `webid_resolver` callable injected. The selection is by CLI flag (`--online`) and by an environment variable for programmatic callers (`FLTA_EVIDENCE_RESOLVER=offline|online`).

**Reasoning.** Reviewer reproducibility wants offline-by-default; the absence of a network dependency is one of the things that makes the audit-trail discipline credible. The online path is the production-faithful one — a real deployment publishes WebID documents on a live server and consumers resolve them at the time of verification. The dashboard exercises the online path because that is the cross-IdP behaviour we are demonstrating.

### Q-EVID-2: Patient key rotation — out of scope, with rationale

We do **not** model key rotation for simulated patient identities in the CPSIoTSec 2026 submission. Each patient has a single Ed25519 keypair generated at `make prepare` time, used for the lifetime of the experiment.

**What key rotation would add (named as future work in §VII).** In a real medical-CPS deployment, a patient's signing key is typically tied to a smart card, a mobile-app keystore, or a clinical-portal credential — all of which expire, get reissued, are revoked on device loss, and are themselves rotated on routine schedules (90 days for clinical credentials is a common ceiling). A consent receipt signed in 2026 with key K_1 must remain verifiable in 2028 even after key K_1 has been retired in favour of K_2. This is a real governance problem and not a research-novel one: the standard solution is a *signing-key timeline document* hosted on the WebID itself, where the WebID document lists every key the subject has ever used together with an `issued_at` / `revoked_at` pair. The verifier walks the timeline at verification time, picks the key that was valid on the signing date, and verifies against it.

**Why it is out of scope here.** Implementing key rotation correctly requires a clock-trust model the experiment does not exercise — the verifier needs to trust the timestamp on every old consent receipt was not tampered with, which is itself a hash-chain-committed claim and rapidly becomes the dominant complexity. For the workshop submission the simpler single-key model is faithful to the protocol semantics the paper actually evaluates; the rotation work belongs in the follow-up paper on the witness service (also named in §VII).

### Q-EVID-3: Coordinator public-key publication — both

The coordinator's public key is published in **two** locations:

- **Committed to the repository** at `solid_deploy/coordinator_pubkey.json`, alongside the other deployment-side artefacts.
- **Served live** at a fixed path on the coordinator's CSS instance: `http://coordinator.css-instance-${N}/coordinator/pubkey.jsonld`.

The verifier reads from the committed file by default and from the live URL when in `--online` mode (matching Q-EVID-1).

**Reasoning.** Each location closes a different attack surface. The committed file gives a reviewer with a fresh clone the ability to verify the chain without any running services — important for the audit-trail-discipline claim. The live URL gives a *future* reviewer the ability to verify retrospectively against the running deployment even if the repository has moved or been deleted. Publishing in both places means a determined adversary would have to compromise both the git history *and* the live CSS instance to substitute a key — both have to fail for the evidence to be undermined. This is the more robust posture compared to publishing in either single location.

Hash equality between the two locations is itself verifiable: the committed file carries the SHA-256 of the live URL's contents at the time it was published; a reviewer running `python -m flta_eval.evidence.verify_coordinator_key --both` confirms the two locations agree.

### Q-EVID-4: One hash-chain block per FL round

Each FL round produces exactly one block in `results/hashchain/round_${N}.json`. For our 20-round runs that yields 20 blocks per training session.

**Reasoning.** The natural unit of activity on the coordinator side is the round: client updates are aggregated, the model is updated, and the next round is gated on round completion. A block-per-round chain lines up exactly with the activity being committed to; the schema's `pet_components[].parameters.rounds` field gives a reviewer the expected block count at a glance, and `assert len(chain) == expected_rounds` is the trivial first verification step.

**Alternatives considered.** A wall-clock-time block frequency (one block per minute, say) decouples the chain from training cadence — useful if rounds are short and one wants finer-grained time-of-commit evidence — but it introduces a dimension that no schema field models (the wall-clock period would have to live somewhere on the card) and complicates the reviewer's mental model. A block-per-aggregation-event scheme that fires at sub-round granularity (e.g. per-client-update) would generate hundreds of blocks per run and dilute the evidence value of any single one. The block-per-round design is the smallest unit that maps directly to a card field, and that is the right granularity for a governance document.

### Q-EVID-5: Absence-as-evidence under partial federation

When a CSS instance is unavailable for a given round, the coordinator still writes a hash-chain block for that round. The block records:

- The round number.
- A normal `model_sha256` and timestamp.
- The `participants_sha256` computed over an explicitly **shortened** participant list, with the missing instance(s) named in a separate `unavailable_instances` field on the block.
- A boolean `partial_round: true` flag for easy filtering.

**Reasoning.** Skipping the block would create exactly the kind of evidence gap a malicious coordinator could exploit retroactively ("we just didn't have a round 7"). Writing a block that explicitly records what happened — and what did not — closes that gap: a reviewer walking the chain sees that round 7 occurred, sees which instance(s) were unavailable, and can cross-reference against the participation logs on the still-available pods. The absence is itself evidence; documenting it preserves the chain's monotonic-time property.

The rule engine reads the `partial_round` flag: a deployment claiming all rounds were full-federation while the chain contains `partial_round: true` blocks would fire a new rule (likely `ASSUR-PARTIAL-ROUND-001`, AMBER, to be added in the rule-engine refresh).

## 8. References (specification side)

- **Solid CG WebID-DPoP draft** — Ed25519 / ES256 algorithm choices; signing protocol on WebID.
- **RFC 7515 (JSON Web Signature)** — JWS format used for the signed consent receipt.
- **Rosenthal et al., arXiv:2310.05731 (2023)** — academic anchor for layering tamper-evidence on Solid pods (cited in paper §VII; we adopt a lighter scheme than theirs by design).
- **IBM Atlas, arXiv:2502.19567 (2025) §4** — the in-toto attestation lineage `hash-chain-committed` evidence_class draws from.
- **Solid Community Forum, "Trustless Cross-POD Verification" (2024)** — the third-party witness pattern we do *not* implement but name as future direction.

---

*Last updated: 2026-06-03. Update when the cryptographic primitives, the file format, or the verification protocol changes. The paper's §VII imports from this document; do not let the paper diverge from this list.*
