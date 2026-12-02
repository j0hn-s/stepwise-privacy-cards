"""
Coordinator-side per-round hash chain.

Each FL round produces a single block under ``results/hashchain/round_${N}.json``.
A block records the round number, a timestamp, the SHA-256 of the aggregated
model, the SHA-256 of the canonical-JSON-encoded participant list, the
SHA-256 of the previous block (zero hash for round 0), the block's own
self-hash, and an Ed25519 signature over the self-hash by the coordinator's
key. Blocks for rounds where one or more CSS instances were unavailable
carry a ``partial_round: true`` flag plus an ``unavailable_instances`` list;
the rule engine reads these flags.

The verifier walks the chain in round order and reports the first block
that fails one of: self-hash recompute, previous-block chain link, or
signature verification.

See docs/specifications/EVIDENCE_SCAFFOLDING.md §2.3 for the block format
and verification protocol.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from flta_eval.evidence.keys import (
    Ed25519KeyPair,
    _b64url,
    _b64url_decode,
)


ZERO_SHA256 = "0" * 64
BLOCK_FILENAME_FMT = "round_{round:04d}.json"


# ─── ChainBlock ──────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class ChainBlock:
    """One hash-chain block, one FL round.

    Fields are written to disk verbatim under
    ``results/hashchain/round_${N:04d}.json``.
    """

    round: int
    timestamp_utc: str
    model_sha256: str
    participants_sha256: str
    prev_block_sha256: str
    block_sha256: str
    coordinator_signature: str           # base64url-encoded Ed25519 signature
    coordinator_webid: str
    partial_round: bool = False
    unavailable_instances: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "ChainBlock":
        return ChainBlock(
            round=int(d["round"]),
            timestamp_utc=d["timestamp_utc"],
            model_sha256=d["model_sha256"],
            participants_sha256=d["participants_sha256"],
            prev_block_sha256=d["prev_block_sha256"],
            block_sha256=d["block_sha256"],
            coordinator_signature=d["coordinator_signature"],
            coordinator_webid=d["coordinator_webid"],
            partial_round=bool(d.get("partial_round", False)),
            unavailable_instances=list(d.get("unavailable_instances", [])),
        )


# ─── Hashing utilities ───────────────────────────────────────────────────────

def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_json(obj) -> str:
    """Canonical JSON serialisation: sorted keys, compact separators, UTF-8."""
    return json.dumps(obj, separators=(",", ":"), sort_keys=True, ensure_ascii=False)


def _participants_sha256(participants: list[str]) -> str:
    """SHA-256 over the canonical-JSON of the sorted participant WebID list."""
    sorted_participants = sorted(participants)
    return _sha256_hex(_canonical_json(sorted_participants).encode("utf-8"))


def model_sha256(model_bytes: bytes) -> str:
    """SHA-256 over the canonical bytes representation of an aggregated model.

    Callers serialise the model however they like (numpy save, torch
    save_dict, etc.) and pass the resulting bytes; the chain treats it as
    opaque. The convention adopted by the harness is `numpy.savez` over
    the parameter dict, sorted by key, then `bytes(buffer.getvalue())`.
    """
    return _sha256_hex(model_bytes)


def _compute_block_sha256(
    *,
    round: int,
    timestamp_utc: str,
    model_sha256_hex: str,
    participants_sha256_hex: str,
    prev_block_sha256: str,
    coordinator_webid: str,
    partial_round: bool,
    unavailable_instances: list[str],
) -> str:
    """Compute the self-hash over the canonical-JSON of every field except
    the signature and the self-hash itself."""
    payload = {
        "round": round,
        "timestamp_utc": timestamp_utc,
        "model_sha256": model_sha256_hex,
        "participants_sha256": participants_sha256_hex,
        "prev_block_sha256": prev_block_sha256,
        "coordinator_webid": coordinator_webid,
        "partial_round": partial_round,
        "unavailable_instances": sorted(unavailable_instances),
    }
    return _sha256_hex(_canonical_json(payload).encode("utf-8"))


# ─── HashChainAppender ───────────────────────────────────────────────────────

class HashChainAppender:
    """Coordinator-side: builds a new block, signs it, writes to disk.

    Idempotent: appending the same round twice to the same chain_dir raises
    a FileExistsError. The harness expects rounds to be written in order;
    out-of-order appends are accepted but the verifier will complain.
    """

    def __init__(self, chain_dir: Path, coordinator_keypair: Ed25519KeyPair) -> None:
        self._chain_dir = chain_dir
        self._chain_dir.mkdir(parents=True, exist_ok=True)
        self._kp = coordinator_keypair

    @property
    def chain_dir(self) -> Path:
        return self._chain_dir

    def _last_block_sha256(self) -> str:
        """Walk on-disk blocks to find the highest-numbered one and return its
        block_sha256. Returns ZERO_SHA256 if no blocks exist yet."""
        blocks = sorted(self._chain_dir.glob("round_*.json"))
        if not blocks:
            return ZERO_SHA256
        latest = blocks[-1]
        try:
            d = json.loads(latest.read_text(encoding="utf-8"))
            return d["block_sha256"]
        except Exception as exc:
            raise RuntimeError(
                f"Could not read last block at {latest}: {exc}"
            ) from exc

    def append(
        self,
        *,
        round: int,
        model_bytes: bytes,
        participants: list[str],
        partial_round: bool = False,
        unavailable_instances: list[str] | None = None,
        timestamp_utc: str | None = None,
    ) -> ChainBlock:
        """Append a new block to the chain.

        Returns the ChainBlock that was written.
        """
        target_path = self._chain_dir / BLOCK_FILENAME_FMT.format(round=round)
        if target_path.exists():
            raise FileExistsError(
                f"Block for round {round} already exists at {target_path}"
            )

        prev = self._last_block_sha256()
        ts = timestamp_utc or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        m_hash = model_sha256(model_bytes)
        p_hash = _participants_sha256(participants)
        unavailable = unavailable_instances or []

        block_hash = _compute_block_sha256(
            round=round,
            timestamp_utc=ts,
            model_sha256_hex=m_hash,
            participants_sha256_hex=p_hash,
            prev_block_sha256=prev,
            coordinator_webid=self._kp.webid,
            partial_round=partial_round,
            unavailable_instances=unavailable,
        )

        signature = self._kp.private_key.sign(bytes.fromhex(block_hash))
        signature_b64 = _b64url(signature)

        block = ChainBlock(
            round=round,
            timestamp_utc=ts,
            model_sha256=m_hash,
            participants_sha256=p_hash,
            prev_block_sha256=prev,
            block_sha256=block_hash,
            coordinator_signature=signature_b64,
            coordinator_webid=self._kp.webid,
            partial_round=partial_round,
            unavailable_instances=sorted(unavailable),
        )

        target_path.write_text(
            json.dumps(block.to_dict(), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return block


# ─── HashChainVerifier ───────────────────────────────────────────────────────

class HashChainVerifier:
    """Walks a chain directory and confirms integrity end-to-end.

    Verification steps per block, in order:
      1. Recompute block_sha256 from the canonical-JSON of the other fields;
         confirm it matches the stored value.
      2. Confirm prev_block_sha256 matches the previous block's block_sha256
         (or ZERO_SHA256 for round 0).
      3. Verify the coordinator_signature against the recomputed block_sha256.

    Returns (ok, errors) where errors is a list of strings — one per
    inconsistent block, in chain order. A clean run returns (True, []).
    """

    def __init__(self, chain_dir: Path, coordinator_pubkey: Ed25519PublicKey) -> None:
        self._chain_dir = chain_dir
        self._coordinator_pubkey = coordinator_pubkey

    def _load_blocks(self) -> list[ChainBlock]:
        block_files = sorted(self._chain_dir.glob("round_*.json"))
        blocks: list[ChainBlock] = []
        for path in block_files:
            d = json.loads(path.read_text(encoding="utf-8"))
            blocks.append(ChainBlock.from_dict(d))
        return blocks

    def verify_all(self) -> tuple[bool, list[str]]:
        errors: list[str] = []
        blocks = self._load_blocks()

        if not blocks:
            return True, []

        # Confirm round numbers are monotonic and start at 0 (or at least gap-free)
        expected_round = blocks[0].round
        for b in blocks:
            if b.round != expected_round:
                errors.append(
                    f"Round-number gap: expected round {expected_round}, "
                    f"got round {b.round}"
                )
            expected_round = b.round + 1

        prev_hash = ZERO_SHA256
        for b in blocks:
            # 1. Recompute the self-hash
            recomputed = _compute_block_sha256(
                round=b.round,
                timestamp_utc=b.timestamp_utc,
                model_sha256_hex=b.model_sha256,
                participants_sha256_hex=b.participants_sha256,
                prev_block_sha256=b.prev_block_sha256,
                coordinator_webid=b.coordinator_webid,
                partial_round=b.partial_round,
                unavailable_instances=b.unavailable_instances,
            )
            if recomputed != b.block_sha256:
                errors.append(
                    f"Round {b.round}: block_sha256 mismatch "
                    f"(stored={b.block_sha256[:12]}…, recomputed={recomputed[:12]}…)"
                )

            # 2. Confirm previous-block link
            if b.prev_block_sha256 != prev_hash:
                errors.append(
                    f"Round {b.round}: prev_block_sha256 mismatch "
                    f"(stored={b.prev_block_sha256[:12]}…, expected={prev_hash[:12]}…)"
                )

            # 3. Verify the signature against the recomputed (= stored, if step 1 passed) hash
            try:
                signature = _b64url_decode(b.coordinator_signature)
                self._coordinator_pubkey.verify(signature, bytes.fromhex(b.block_sha256))
            except InvalidSignature:
                errors.append(
                    f"Round {b.round}: coordinator signature failed verification"
                )
            except Exception as exc:
                errors.append(
                    f"Round {b.round}: signature decode/verify error: {exc}"
                )

            prev_hash = b.block_sha256

        return len(errors) == 0, errors
