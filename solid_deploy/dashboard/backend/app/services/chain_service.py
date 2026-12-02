"""Hash-chain read + verify operations."""

from __future__ import annotations

import json

from app.config import Settings, get_settings
from app.models.chain import ChainBlockOut, ChainVerifyResult


class ChainService:
    def __init__(self, settings: Settings | None = None) -> None:
        self._s = settings or get_settings()

    def _active_chain_dir(self):
        """The chain to display. Runs write to results/hashchain/<config_hash>/,
        so prefer the most-recently-written per-config subdir; fall back to blocks
        directly under hashchain/ (e.g. the integration check's chain)."""
        root = self._s.hashchain_dir
        if not root.exists():
            return None
        if any(root.glob("round_*.json")):
            return root
        subdirs = [d for d in root.iterdir() if d.is_dir() and any(d.glob("round_*.json"))]
        if not subdirs:
            return None
        return max(subdirs, key=lambda d: max(p.stat().st_mtime for p in d.glob("round_*.json")))

    # ── Public API ───────────────────────────────────────────────────────

    def list_blocks(self) -> list[ChainBlockOut]:
        """Return the active chain's blocks in round order."""
        chain_dir = self._active_chain_dir()
        if chain_dir is None:
            return []
        out: list[ChainBlockOut] = []
        for p in sorted(chain_dir.glob("round_*.json")):
            d = json.loads(p.read_text())
            out.append(ChainBlockOut(**d))
        return out

    def verify(self) -> ChainVerifyResult:
        """Re-run the chain verifier against the coordinator pubkey on disk."""
        from flta_eval.evidence.hashchain import HashChainVerifier
        from flta_eval.evidence.keys import Ed25519KeyPair, WebIDDocument

        if not self._s.coordinator_pubkey.exists():
            return ChainVerifyResult(
                ok=False, n_blocks=0,
                errors=[f"coordinator public key not found at {self._s.coordinator_pubkey}"],
            )
        try:
            doc = json.loads(self._s.coordinator_pubkey.read_text())
            if doc.get("@id") and "publicKey" in doc:
                pub = WebIDDocument.extract_public_key(doc)
            else:
                pub = Ed25519KeyPair.from_public_jwk(doc)
        except Exception as exc:
            return ChainVerifyResult(
                ok=False, n_blocks=0,
                errors=[f"could not load coordinator public key: {exc}"],
            )

        chain_dir = self._active_chain_dir()
        if chain_dir is None:
            return ChainVerifyResult(ok=True, n_blocks=0, errors=[])
        verifier = HashChainVerifier(chain_dir, pub)
        ok, errors = verifier.verify_all()
        n = len(sorted(chain_dir.glob("round_*.json")))
        return ChainVerifyResult(ok=ok, n_blocks=n, errors=errors)
