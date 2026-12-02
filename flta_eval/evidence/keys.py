"""
Ed25519 keypair generation, serialisation, and WebID-document scaffolding.

The harness generates one keypair per simulated patient at `make prepare`
time, and a single coordinator keypair. Private keys live next to the pod
they belong to; public keys are exposed via WebID documents that the
verifier reads either from disk (offline mode) or from the running CSS
instance (online mode, via the `webid_resolver` callable injected into
ConsentVerifier).

Algorithm choice: Ed25519 across the board. See
docs/specifications/EVIDENCE_SCAFFOLDING.md §2.1 for the rationale.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)


def _b64url(b: bytes) -> str:
    """RFC 7515 base64url encoding (no padding)."""
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def _b64url_decode(s: str) -> bytes:
    """RFC 7515 base64url decoding (padding restored)."""
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


@dataclass(frozen=True)
class Ed25519KeyPair:
    """A bundled Ed25519 keypair plus the WebID the keypair belongs to.

    The WebID is the URI identifying the key-holder (e.g. a patient or the
    coordinator). It is bound to the keypair at generation time so that any
    code holding a keypair instance can also produce a self-describing
    WebID document for the public half.
    """

    private_key: Ed25519PrivateKey
    public_key: Ed25519PublicKey
    webid: str

    def public_jwk(self) -> dict:
        """Return the public key as a JWK (RFC 7517) for inclusion in JWS or WebID."""
        raw = self.public_key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        return {
            "kty": "OKP",
            "crv": "Ed25519",
            "x": _b64url(raw),
            "use": "sig",
            "alg": "EdDSA",
        }

    @staticmethod
    def from_public_jwk(jwk: dict) -> Ed25519PublicKey:
        """Build an Ed25519PublicKey from a JWK dict. The inverse of public_jwk()."""
        if jwk.get("kty") != "OKP" or jwk.get("crv") != "Ed25519":
            raise ValueError(
                f"Expected OKP/Ed25519 JWK, got kty={jwk.get('kty')!r} crv={jwk.get('crv')!r}"
            )
        raw = _b64url_decode(jwk["x"])
        return Ed25519PublicKey.from_public_bytes(raw)


def generate_keypair(webid: str) -> Ed25519KeyPair:
    """Generate a fresh Ed25519 keypair for the given WebID."""
    sk = Ed25519PrivateKey.generate()
    pk = sk.public_key()
    return Ed25519KeyPair(private_key=sk, public_key=pk, webid=webid)


def save_keypair(kp: Ed25519KeyPair, dest_dir: Path) -> None:
    """Serialise the keypair to ``dest_dir``.

    Writes three files:
      - ``private_key.ed25519`` — PEM-encoded private key (no passphrase;
        these are project-scoped simulated patient keys, not security-
        sensitive in this experimental context).
      - ``public_key.ed25519`` — PEM-encoded public key.
      - ``webid.jsonld`` — minimal WebID document containing the public JWK.

    The trio is the offline-resolution unit: the consent verifier reads
    ``webid.jsonld`` to get the public key without needing a live CSS
    instance.
    """
    dest_dir.mkdir(parents=True, exist_ok=True)

    priv_pem = kp.private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub_pem = kp.public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    (dest_dir / "private_key.ed25519").write_bytes(priv_pem)
    (dest_dir / "public_key.ed25519").write_bytes(pub_pem)

    webid_doc = WebIDDocument.build(webid=kp.webid, public_jwk=kp.public_jwk())
    (dest_dir / "webid.jsonld").write_text(
        json.dumps(webid_doc, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def load_keypair(src_dir: Path) -> Ed25519KeyPair:
    """Load an Ed25519 keypair previously written by ``save_keypair``."""
    priv_pem = (src_dir / "private_key.ed25519").read_bytes()
    sk = serialization.load_pem_private_key(priv_pem, password=None)
    if not isinstance(sk, Ed25519PrivateKey):
        raise ValueError(
            f"Expected Ed25519PrivateKey from {src_dir / 'private_key.ed25519'}, "
            f"got {type(sk).__name__}"
        )

    webid_doc = json.loads((src_dir / "webid.jsonld").read_text(encoding="utf-8"))
    webid = webid_doc["@id"]

    return Ed25519KeyPair(
        private_key=sk,
        public_key=sk.public_key(),
        webid=webid,
    )


class WebIDDocument:
    """Build and parse minimal WebID documents.

    The shape of the document follows the WebID-OIDC convention with a
    JWK-set ``publicKey`` field. We intentionally use a compact subset of
    the full WebID profile spec — the verifier only needs the public key
    and the subject WebID.
    """

    @staticmethod
    def build(webid: str, public_jwk: dict) -> dict:
        """Return a JSON-LD dict suitable for writing as ``webid.jsonld``."""
        return {
            "@context": [
                "https://www.w3.org/ns/solid/terms",
                "https://www.w3.org/2018/credentials/v1",
            ],
            "@id": webid,
            "type": "Person",
            "publicKey": [
                {
                    "id": f"{webid}#key-0",
                    "controller": webid,
                    "publicKeyJwk": public_jwk,
                }
            ],
        }

    @staticmethod
    def extract_public_key(doc: dict, key_id: str | None = None) -> Ed25519PublicKey:
        """Extract the Ed25519 public key from a WebID document.

        If ``key_id`` is given, find the entry whose ``id`` matches; otherwise
        pick the first public key in the document.
        """
        keys = doc.get("publicKey") or []
        if not keys:
            raise ValueError(f"WebID document {doc.get('@id')!r} has no publicKey entry")

        if key_id is None:
            entry = keys[0]
        else:
            for k in keys:
                if k.get("id") == key_id:
                    entry = k
                    break
            else:
                raise ValueError(
                    f"WebID document {doc.get('@id')!r} has no publicKey with id {key_id!r}"
                )

        jwk = entry.get("publicKeyJwk")
        if not jwk:
            raise ValueError(
                f"publicKey entry {entry.get('id')!r} has no publicKeyJwk"
            )
        return Ed25519KeyPair.from_public_jwk(jwk)
