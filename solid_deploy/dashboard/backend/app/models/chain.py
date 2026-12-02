"""Hash-chain related Pydantic shapes."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ChainBlockOut(BaseModel):
    """One block as exposed to the frontend.

    Mirrors flta_eval.evidence.hashchain.ChainBlock but lifts the
    coordinator's signature into a separately-fetchable shape.
    """
    round: int
    timestamp_utc: str
    model_sha256: str
    participants_sha256: str
    prev_block_sha256: str
    block_sha256: str
    coordinator_signature: str
    coordinator_webid: str
    partial_round: bool = False
    unavailable_instances: list[str] = Field(default_factory=list)


class ChainVerifyResult(BaseModel):
    """Outcome of a chain verification pass."""
    ok: bool
    n_blocks: int
    errors: list[str] = Field(default_factory=list)
