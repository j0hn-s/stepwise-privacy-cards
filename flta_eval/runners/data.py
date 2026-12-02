"""Single data-assembly point for the runners.

Every SQ runner (and the dashboard) builds its silo-pooled `pod_data` here, so
there is no per-notebook drift in how the partition is turned into clients.
"""

from __future__ import annotations

from flta_eval import datasets, silos
from flta_eval.runners.spec import RunSpec


def load_dataset(spec: RunSpec) -> dict:
    """The central BloodMNIST arrays + metadata (n_classes, input_dim)."""
    return datasets.load_bloodmnist(spec.repo_root / "data")


def build_silos(spec: RunSpec) -> tuple[silos.SiloPlan, silos.SiloData, dict]:
    """Return (silo plan, silo-pooled data, dataset dict) for this spec."""
    ds = load_dataset(spec)
    plan = spec.silo_plan()
    data = silos.build_silo_pod_data(plan, spec.repo_root / "data")
    return plan, data, ds
