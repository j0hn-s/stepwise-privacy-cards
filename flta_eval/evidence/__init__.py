"""
flta_eval.evidence — cryptographic evidence layer.

Two evidence classes are produced by the harness:

  * Signed consent receipts per patient pod (`signed-record` in YAPS 2.0)
  * Per-round coordinator hash-chain commitments (`hash-chain-committed`)

Both use Ed25519 signing throughout (RFC 8032). The signed consent receipt is
a compact JWS (RFC 7515) with payload-detached form supported for streaming
contexts; the hash-chain block is a JSON object with a JWS attached to the
self-hash of the block.

Reviewer verification is offline by default: the verifier reads WebID
documents and coordinator public keys from disk. Online verification (against
running CSS instances and the live coordinator service) is opt-in via the
`--online` CLI flag and the `FLTA_EVIDENCE_RESOLVER=online` environment
variable.

See docs/specifications/EVIDENCE_SCAFFOLDING.md for the full design.
"""

from flta_eval.evidence.keys import (
    Ed25519KeyPair,
    WebIDDocument,
    generate_keypair,
    load_keypair,
    save_keypair,
)
from flta_eval.evidence.consent import (
    ConsentReceipt,
    ConsentSigner,
    ConsentVerifier,
)
from flta_eval.evidence.hashchain import (
    ChainBlock,
    HashChainAppender,
    HashChainVerifier,
)

__all__ = [
    "Ed25519KeyPair",
    "WebIDDocument",
    "generate_keypair",
    "load_keypair",
    "save_keypair",
    "ConsentReceipt",
    "ConsentSigner",
    "ConsentVerifier",
    "ChainBlock",
    "HashChainAppender",
    "HashChainVerifier",
]
