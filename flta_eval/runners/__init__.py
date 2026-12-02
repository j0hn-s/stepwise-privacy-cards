"""Shared runner layer.

One place both the notebooks and the dashboard backend call, so every study
question's result record is byte-identical regardless of surface (see
`docs/specifications/CROSS_SILO_TOPOLOGY.md` and DASHBOARD_DESIGN §6).
"""

from __future__ import annotations

from flta_eval.runners.data import build_silos, load_dataset
from flta_eval.runners.output import RunOutput
from flta_eval.runners.registry import SQ_RUNNERS, load_runners, register
from flta_eval.runners.spec import RunSpec
from flta_eval.runners.train import ReleaseRun, train_release

__all__ = [
    "RunSpec",
    "RunOutput",
    "ReleaseRun",
    "build_silos",
    "load_dataset",
    "train_release",
    "SQ_RUNNERS",
    "load_runners",
    "register",
]
