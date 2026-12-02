"""Round-step models for the step-by-step FL inspection panel."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


RoundStepName = Literal[
    "pod-read", "local-training", "dp-noise-clip",
    "aggregate", "rule-evaluation", "result-write", "chain-block",
]


class RoundConfig(BaseModel):
    """The configuration the user dialled in via the variable panel.

    All fields map directly to flta_eval.fl.FLConfig — see that
    dataclass for the canonical definitions. The defaults here mirror
    the paper's headline configuration.
    """
    # Ranges are deliberately wide so the dashboard can explore the FL training
    # budget (T, local steps) and show how convergence + the worst-record metric
    # change — T=20 was an inherited, unjustified default (see
    # docs/specifications/DP_MECHANISM.md, scripts/convergence_probe.py).
    n_rounds: int = Field(20, ge=1, le=400)
    client_steps: int = Field(8, ge=1, le=64)
    client_batch_size: int = Field(32, ge=4, le=256)
    clip_norm: float = Field(1.0, gt=0)
    noise_multiplier: float = Field(0.5, ge=0)
    sample_clients_per_round: int | None = None
    secure_aggregation: bool = False
    n_instances: int = Field(2, ge=1, le=5)
    threat_profile: Literal[
        "honest-but-curious-server",
        "malicious-server",
        "malicious-client",
    ] = "honest-but-curious-server"


class RoundStepRecord(BaseModel):
    """One step of one round, returned to the frontend for inspection."""
    step: RoundStepName
    description: str
    payload: dict = Field(default_factory=dict)
    duration_ms: float = 0.0


class RoundResult(BaseModel):
    """A completed round's record, summarised for the frontend."""
    round_index: int
    sampled_pod_ids: list[int]
    test_accuracy: float | None = None
    per_step: list[RoundStepRecord] = Field(default_factory=list)


class RoundRunResponse(BaseModel):
    """Top-level response from POST /api/round/run.

    Streams via SSE when invoked with text/event-stream; falls back to
    a single JSON response otherwise.
    """
    config: RoundConfig
    rounds: list[RoundResult]
    final_test_accuracy: float | None = None
