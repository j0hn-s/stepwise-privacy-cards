#!/usr/bin/env python3
"""
CLI: walk a hash-chain directory and verify integrity end-to-end.

Usage:
    python -m flta_eval.evidence.verify_chain <chain-dir> [--coordinator-pubkey <path>]

Examples:
    # Default coordinator key location
    python -m flta_eval.evidence.verify_chain results/hashchain/

    # Explicit pubkey location
    python -m flta_eval.evidence.verify_chain results/hashchain/ \\
        --coordinator-pubkey solid_deploy/coordinator_pubkey.json

Exit codes:
    0 — all blocks verified clean
    1 — verification failed (at least one error reported)
    2 — input error (missing directory or pubkey)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from flta_eval.evidence.keys import Ed25519KeyPair, WebIDDocument


def _load_coordinator_pubkey(path: Path):
    """Load the coordinator's Ed25519 public key from a JSON file.

    Supported formats:
      - WebID-document-shaped JSON (with @id and publicKey[])
      - Bare JWK (kty: OKP, crv: Ed25519, x: ...)
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("@id") and "publicKey" in data:
        return WebIDDocument.extract_public_key(data)
    if data.get("kty") == "OKP" and data.get("crv") == "Ed25519":
        return Ed25519KeyPair.from_public_jwk(data)
    raise ValueError(
        f"Cannot interpret coordinator pubkey at {path}: "
        f"expected WebID JSON-LD or bare Ed25519 JWK"
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verify a coordinator-side hash chain end-to-end."
    )
    parser.add_argument("chain_dir", help="Directory containing round_*.json blocks")
    parser.add_argument(
        "--coordinator-pubkey",
        default="solid_deploy/coordinator_pubkey.json",
        help="Path to the coordinator's public-key JSON (WebID-document or bare JWK)",
    )
    args = parser.parse_args()

    chain_dir = Path(args.chain_dir)
    if not chain_dir.exists() or not chain_dir.is_dir():
        print(f"ERROR: chain directory not found: {chain_dir}", file=sys.stderr)
        return 2

    pubkey_path = Path(args.coordinator_pubkey)
    if not pubkey_path.exists():
        print(f"ERROR: coordinator pubkey not found: {pubkey_path}", file=sys.stderr)
        return 2

    try:
        pubkey = _load_coordinator_pubkey(pubkey_path)
    except Exception as exc:
        print(f"ERROR: could not load coordinator pubkey: {exc}", file=sys.stderr)
        return 2

    from flta_eval.evidence.hashchain import HashChainVerifier
    verifier = HashChainVerifier(chain_dir, pubkey)
    ok, errors = verifier.verify_all()

    block_count = len(sorted(chain_dir.glob("round_*.json")))

    if ok:
        print(f"OK {block_count} blocks verified in {chain_dir}")
        return 0
    else:
        print(f"FAIL {block_count} blocks scanned in {chain_dir}, {len(errors)} errors:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
