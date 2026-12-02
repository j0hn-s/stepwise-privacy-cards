#!/usr/bin/env python3
"""
CLI: verify a JWS-encoded consent receipt against the patient's WebID public key.

Usage:
    python -m flta_eval.evidence.verify_consent <consent.jws-path> [--pods-dir <path>] [--online] [--manifest <path>]

Examples:
    # Offline (default): resolve WebID from pods/persona_*/webid.jsonld
    python -m flta_eval.evidence.verify_consent pods/persona_001/consent.jws

    # Offline with explicit pods directory
    python -m flta_eval.evidence.verify_consent /tmp/some_receipt.jws --pods-dir ./pods

    # Online: resolve the real, live CSS-assigned URL via
    # solid_deploy/populated_manifest.json (requires `docker compose up`
    # + `python solid_deploy/populate.py` to have been run first)
    python -m flta_eval.evidence.verify_consent pods/persona_001/consent.jws --online

Exit codes:
    0 — verification succeeded
    1 — verification failed (signature, payload, webid mismatch, etc.)
    2 — input error (missing file, malformed JWS, etc.)
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from cryptography.exceptions import InvalidSignature

from flta_eval.evidence.consent import (
    ConsentVerifier,
    offline_resolver_from_pods_dir,
    online_resolver_via_manifest,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verify a JWS-encoded consent receipt."
    )
    parser.add_argument("jws_path", help="Path to the .jws file to verify")
    parser.add_argument(
        "--pods-dir",
        default="./pods",
        help="Pods directory containing persona_*/webid.jsonld for offline resolution",
    )
    parser.add_argument(
        "--online",
        action="store_true",
        help="Resolve the real, live CSS-assigned WebID URL via "
             "solid_deploy/populated_manifest.json, rather than from disk",
    )
    parser.add_argument(
        "--manifest",
        default="./solid_deploy/populated_manifest.json",
        help="Path to populate.py's output manifest (--online mode only)",
    )
    args = parser.parse_args()

    # Respect environment variable as a default for the online flag
    env = os.environ.get("FLTA_EVIDENCE_RESOLVER", "").lower()
    if env == "online" and not args.online:
        args.online = True

    jws_path = Path(args.jws_path)
    if not jws_path.exists():
        print(f"ERROR: file not found: {jws_path}", file=sys.stderr)
        return 2

    try:
        jws = jws_path.read_text(encoding="utf-8").strip()
    except Exception as exc:
        print(f"ERROR: could not read {jws_path}: {exc}", file=sys.stderr)
        return 2

    pods_dir = Path(args.pods_dir)
    if not pods_dir.exists():
        print(f"ERROR: pods directory not found: {pods_dir}", file=sys.stderr)
        return 2

    if args.online:
        manifest_path = Path(args.manifest)
        if not manifest_path.exists():
            print(f"ERROR: manifest not found: {manifest_path} — run "
                  f"`docker compose up -d && python solid_deploy/populate.py` first",
                  file=sys.stderr)
            return 2
        resolver = online_resolver_via_manifest(pods_dir, manifest_path)
        print(f"[verify-consent] mode=online manifest={manifest_path}", file=sys.stderr)
    else:
        resolver = offline_resolver_from_pods_dir(pods_dir)
        print(f"[verify-consent] mode=offline pods_dir={pods_dir}", file=sys.stderr)

    verifier = ConsentVerifier(resolver)

    try:
        receipt = verifier.verify(jws)
    except InvalidSignature as exc:
        print(f"FAIL signature: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"FAIL malformed: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"FAIL unexpected: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print(f"OK consent receipt {receipt.receipt_id} from {receipt.patient_webid}")
    print(f"   purpose       : {receipt.purpose}")
    print(f"   granted_at    : {receipt.granted_at}")
    print(f"   expires_at    : {receipt.expires_at}")
    print(f"   scope         : {', '.join(receipt.scope)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
