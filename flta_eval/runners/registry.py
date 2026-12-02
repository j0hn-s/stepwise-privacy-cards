"""SQ runner registry — dashboard + CLI dispatch.

Each per-SQ module registers its `run_<sq>` here via `@register("sqN")`. The
dashboard's HarnessService and any CLI dispatch look runners up by key, so a
new SQ becomes available everywhere by landing one module. Runner modules are
imported lazily by `load_runners()` to avoid import cycles at package import.
"""

from __future__ import annotations

from typing import Callable

from flta_eval.runners.output import RunOutput
from flta_eval.runners.spec import RunSpec

SQ_RUNNERS: dict[str, Callable[[RunSpec], RunOutput]] = {}


def register(sq: str) -> Callable[[Callable[[RunSpec], RunOutput]], Callable[[RunSpec], RunOutput]]:
    def _wrap(fn: Callable[[RunSpec], RunOutput]) -> Callable[[RunSpec], RunOutput]:
        SQ_RUNNERS[sq] = fn
        return fn
    return _wrap


def load_runners() -> dict[str, Callable[[RunSpec], RunOutput]]:
    """Import the per-SQ runner modules so they self-register, then return the
    populated registry. Safe to call repeatedly. Modules are added here as they
    land (see docs/STATUS_OPEN_QUESTIONS.md)."""
    import importlib

    # Per-SQ modules to import as they are implemented. Missing modules are
    # skipped so the foundation is usable before every SQ exists.
    for mod in (
        "flta_eval.runners.sq1_per_record",
        "flta_eval.runners.sq1_subject",
        "flta_eval.runners.sq1_gradinv",
        "flta_eval.runners.sq1_canary",
        "flta_eval.runners.sq2_fidelity",
        "flta_eval.runners.sq3_battery",
        "flta_eval.runners.sq5_scalar",
        "flta_eval.runners.sq6_tee",
        "flta_eval.runners.sq7_devhet",
        "flta_eval.runners.sq8_edge",
    ):
        try:
            importlib.import_module(mod)
        except ModuleNotFoundError:
            continue
    return SQ_RUNNERS
