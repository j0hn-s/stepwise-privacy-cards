"""Commit a release run's FL rounds to the coordinator hash chain.

One signed block per round under ``results/hashchain/<config_hash16>/`` —
keyed by config hash so re-running an identical configuration rewrites its own
chain and never collides with another run's. The block records the aggregated
model hash and the participating silos; rounds where a silo was unavailable are
marked ``partial_round`` with the missing silos listed (EVIDENCE_SCAFFOLDING
§Q-EVID-5). The chain is verified end-to-end before returning — a verification
failure is a hard error, matching the integration check's posture.

This is the ``hash-chain-committed`` evidence class. Per `flta_eval.evidence.
limits`, it is coordinator-signed tamper-evidence of the observed round
sequence — useful and verifiable, but not a neutral witness and not binding on
the pod owners (who hold a deletable copy). We do not over-claim it.
"""

from __future__ import annotations

import io

import numpy as np

from flta_eval.evidence import keys
from flta_eval.evidence.hashchain import ChainBlock, HashChainAppender, HashChainVerifier
from flta_eval.runners.spec import RunSpec
from flta_eval.runners.train import ReleaseRun


def _serialise_aggregate(aggregate_grad: dict[str, np.ndarray]) -> bytes:
    """Deterministic bytes for the aggregated model: ``np.savez`` over the
    parameter dict sorted by key (the convention in `hashchain.model_sha256`)."""
    buf = io.BytesIO()
    np.savez(buf, **{k: aggregate_grad[k] for k in sorted(aggregate_grad)})
    return buf.getvalue()


def silo_participant_webid(silo_id: int) -> str:
    """Stable identifier for a silo in the participant commitment.

    Mirrors the CSS-instance naming used elsewhere (`flta_eval/pods.py`):
    each silo maps to one CSS instance / trust.
    """
    return f"https://css-instance-{silo_id}.example.org/profile/card#fl-silo"


def chain_dir_for(spec: RunSpec):
    return spec.repo_root / "results" / "hashchain" / spec.config_hash()[:16]


def commit_rounds_to_chain(spec: RunSpec, release: ReleaseRun) -> list[ChainBlock]:
    """Append one signed block per FL round and verify the chain.

    Partial rounds are inferred from each ``RoundRecord.sampled_clients``: any
    silo not present that round is recorded as unavailable. With full
    participation (today's default) every block is a full round; O4 (silo
    availability / device dropout) will populate the partial-round path without
    any change here.
    """
    kp = keys.load_keypair(spec.repo_root / "solid_deploy" / "coordinator")

    chain_dir = chain_dir_for(spec)
    chain_dir.mkdir(parents=True, exist_ok=True)
    # Fresh chain for this config hash (idempotent re-run).
    for stale in chain_dir.glob("round_*.json"):
        stale.unlink()

    appender = HashChainAppender(chain_dir, kp)
    all_silos = set(range(release.plan.n_silos))

    blocks: list[ChainBlock] = []
    for rec in release.round_records:
        present = sorted(set(rec.sampled_clients))
        unavailable = sorted(all_silos - set(present))
        block = appender.append(
            round=rec.round_index,
            model_bytes=_serialise_aggregate(rec.aggregate_grad),
            participants=[silo_participant_webid(s) for s in present],
            partial_round=bool(unavailable),
            unavailable_instances=[silo_participant_webid(s) for s in unavailable],
        )
        blocks.append(block)

    ok, errors = HashChainVerifier(chain_dir, kp.public_key).verify_all()
    if not ok:
        raise RuntimeError(f"hash-chain verification failed for {chain_dir}: {errors}")

    return blocks
