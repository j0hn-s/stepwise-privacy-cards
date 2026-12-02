"""
Signed consent receipts as compact JWS (RFC 7515).

Each patient pod holds a ``consent.jws`` produced by ConsentSigner using
the patient's Ed25519 keypair. The verifier reads the JWS, resolves the
patient's WebID document (offline by file, or online by HTTP), confirms
the signature against the public key in the WebID, and returns the
deserialised ConsentReceipt dataclass on success — or raises with a
specific failure message naming the first inconsistency.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.exceptions import InvalidSignature

from flta_eval.evidence.keys import (
    Ed25519KeyPair,
    WebIDDocument,
    _b64url,
    _b64url_decode,
)


# Type alias: a WebID resolver is anything that turns a WebID URI into the
# JSON-LD document. The verifier accepts a callable so that offline (file-
# system) and online (HTTP) resolution share a single code path.
WebIDResolver = Callable[[str], dict]


# ─── ConsentReceipt ──────────────────────────────────────────────────────────

@dataclass(frozen=True)
class ConsentReceipt:
    """The payload of a signed consent receipt.

    Fields:
      patient_webid : URI identifying the patient (the JWS signer)
      purpose       : human-readable statement of the use being consented to
      granted_at    : ISO-8601 UTC timestamp at which consent was given
      expires_at    : ISO-8601 UTC timestamp (or None for unbounded)
      scope         : list of granted operations (e.g.
                      ["read:imaging-slice", "participation-log:append-only"])
      receipt_id    : opaque identifier (e.g. UUID); used to deduplicate /
                      reference the receipt elsewhere on the card
    """

    patient_webid: str
    purpose: str
    granted_at: str
    expires_at: str | None
    scope: list[str]
    receipt_id: str

    def to_payload_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_payload_dict(d: dict) -> "ConsentReceipt":
        return ConsentReceipt(
            patient_webid=d["patient_webid"],
            purpose=d["purpose"],
            granted_at=d["granted_at"],
            expires_at=d.get("expires_at"),
            scope=list(d["scope"]),
            receipt_id=d["receipt_id"],
        )


# ─── ConsentSigner ───────────────────────────────────────────────────────────

class ConsentSigner:
    """Sign a ConsentReceipt with the patient's Ed25519 key.

    Produces a compact JWS string of the form
        BASE64URL(header).BASE64URL(payload).BASE64URL(signature)

    The header pins ``alg=EdDSA`` and ``kid`` to the WebID's first key id.
    """

    def __init__(self, keypair: Ed25519KeyPair) -> None:
        if not isinstance(keypair.private_key, Ed25519PrivateKey):
            raise TypeError("ConsentSigner requires an Ed25519 keypair")
        self._kp = keypair

    def sign(self, receipt: ConsentReceipt) -> str:
        if receipt.patient_webid != self._kp.webid:
            raise ValueError(
                f"Receipt webid {receipt.patient_webid!r} does not match signer "
                f"webid {self._kp.webid!r}"
            )

        header = {
            "alg": "EdDSA",
            "typ": "consent-receipt+jws",
            "kid": f"{self._kp.webid}#key-0",
        }
        header_b64 = _b64url(json.dumps(header, separators=(",", ":")).encode("utf-8"))

        payload_json = json.dumps(receipt.to_payload_dict(), separators=(",", ":"), sort_keys=True)
        payload_b64 = _b64url(payload_json.encode("utf-8"))

        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        signature = self._kp.private_key.sign(signing_input)
        signature_b64 = _b64url(signature)

        return f"{header_b64}.{payload_b64}.{signature_b64}"


# ─── ConsentVerifier ─────────────────────────────────────────────────────────

class ConsentVerifier:
    """Verify a JWS-encoded consent receipt against the WebID public key.

    The verifier accepts a ``webid_resolver`` callable. Two built-in resolvers
    are provided in this module (offline_resolver_from_pods_dir, http_resolver);
    callers can also supply their own for testing.
    """

    def __init__(self, webid_resolver: WebIDResolver) -> None:
        self._resolve = webid_resolver

    def verify(self, jws: str) -> ConsentReceipt:
        """Verify a JWS string and return the deserialised ConsentReceipt.

        Raises:
          ValueError on malformed input, missing fields, or webid mismatch.
          InvalidSignature on bad signature.
        """
        parts = jws.split(".")
        if len(parts) != 3:
            raise ValueError(
                f"Malformed JWS: expected 3 dot-separated parts, got {len(parts)}"
            )

        header_b64, payload_b64, signature_b64 = parts

        try:
            header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
            payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
            signature = _b64url_decode(signature_b64)
        except Exception as exc:
            raise ValueError(f"Malformed JWS encoding: {exc}") from exc

        if header.get("alg") != "EdDSA":
            raise ValueError(
                f"Unsupported alg {header.get('alg')!r}; only EdDSA accepted"
            )
        if header.get("typ") != "consent-receipt+jws":
            raise ValueError(
                f"Unexpected typ {header.get('typ')!r}; expected consent-receipt+jws"
            )

        webid = payload.get("patient_webid")
        if not webid:
            raise ValueError("Payload missing patient_webid")

        kid = header.get("kid")
        if kid and not kid.startswith(webid):
            raise ValueError(
                f"kid {kid!r} does not belong to webid {webid!r}"
            )

        webid_doc = self._resolve(webid)
        public_key = WebIDDocument.extract_public_key(webid_doc, key_id=kid)

        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        try:
            public_key.verify(signature, signing_input)
        except InvalidSignature:
            raise InvalidSignature(
                f"Signature verification failed for consent receipt from {webid!r}"
            )

        return ConsentReceipt.from_payload_dict(payload)


# ─── Built-in resolvers ──────────────────────────────────────────────────────

def offline_resolver_from_pods_dir(pods_dir: Path) -> WebIDResolver:
    """Return a resolver that reads WebID documents from ``pods_dir/persona_*/webid.jsonld``.

    The default resolver for ``make test`` and any reproduction that does
    not require live CSS instances.
    """
    def _resolve(webid: str) -> dict:
        # Walk all webid.jsonld files; the @id field is the canonical match.
        # This is O(n) per resolve which is acceptable at our 500-pod scale.
        for path in sorted(pods_dir.glob("persona_*/webid.jsonld")):
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if doc.get("@id") == webid:
                return doc
        raise ValueError(
            f"No WebID document with @id={webid!r} found under {pods_dir}"
        )
    return _resolve


def http_resolver(timeout_s: float = 5.0) -> WebIDResolver:
    """Return a resolver that GETs the WebID URI directly.

    Only works if the WebID in the receipt is itself a real, dereferenceable
    host. It isn't here: prepare.py mints a deterministic, symbolic WebID
    (``https://patient-<id>.css-instance-N.example.org/...``) for
    reproducibility, which is a different identifier from wherever
    populate.py actually provisions the pod at runtime
    (``http://localhost:300N/...``). Calling this against those receipts
    will fail to resolve — use ``online_resolver_via_manifest`` instead,
    which reconciles the two. Kept for callers with genuinely
    self-dereferencing WebIDs (e.g. a future non-symbolic deployment).
    """
    import requests

    def _resolve(webid: str) -> dict:
        resp = requests.get(
            webid,
            headers={"Accept": "application/ld+json, application/json"},
            timeout=timeout_s,
        )
        resp.raise_for_status()
        return resp.json()
    return _resolve


def online_resolver_via_manifest(
    pods_dir: Path, manifest_path: Path, timeout_s: float = 5.0,
) -> WebIDResolver:
    """Resolve a symbolic WebID by GETting the *real* webid.jsonld URL a
    live CSS instance is actually serving it at — reconciling the two
    identity namespaces named in solid_deploy/README.md's "What it does
    NOT exercise" section.

    The symbolic WebID in a signed receipt (``https://patient-<id>.css-
    instance-N.example.org/...``, minted by scripts/prepare.py for
    reproducibility) is not itself dereferenceable. ``populate.py``
    records, in ``populated_manifest.json``, which real CSS-assigned URL
    each ``subject_id`` actually landed at. This resolver: (1) finds which
    subject_id owns the symbolic WebID by walking ``pods_dir`` exactly as
    ``offline_resolver_from_pods_dir`` does, (2) looks up that subject's
    real ``webid.jsonld`` URL in the manifest, (3) GETs it live. The
    signature check that follows is therefore genuinely exercising the
    live deployment, not disk — the earlier lookup is pure plumbing to
    find the right URL, not a shortcut around verification.
    """
    import requests

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    by_subject = {e["subject_id"]: e for e in manifest.get("entries", []) if "error" not in e}

    def _resolve(webid: str) -> dict:
        for path in sorted(pods_dir.glob("persona_*/webid.jsonld")):
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if doc.get("@id") != webid:
                continue
            subject_id = path.parent.name
            entry = by_subject.get(subject_id)
            if entry is None:
                raise ValueError(
                    f"{subject_id!r} (webid={webid!r}) is not in {manifest_path} — "
                    "populate.py hasn't provisioned this pod on the live federation"
                )
            real_url = entry["resources"]["webid.jsonld"]
            resp = requests.get(
                real_url,
                headers={"Accept": "application/ld+json, application/json"},
                timeout=timeout_s,
            )
            resp.raise_for_status()
            return resp.json()
        raise ValueError(
            f"No WebID document with @id={webid!r} found under {pods_dir}"
        )
    return _resolve
