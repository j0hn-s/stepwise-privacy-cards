"""Guard: the dashboard runs the SAME pipeline as a direct runner call.

DASHBOARD_DESIGN §6 — "a discrepancy between the dashboard and `make eval` is a
bug, not a different mode of computation." The dashboard's HarnessService builds
a RunSpec from the user's RoundConfig; a notebook / `scripts/run_sq.py` builds a
RunSpec directly. If both map to the same canonical config hash and seed
namespace, they are guaranteed to produce byte-identical results (modulo
timestamp), because every downstream seed and the result record derive from
those. This test asserts that equality cheaply (no FL run needed)."""

from __future__ import annotations

import os
from pathlib import Path


def test_dashboard_spec_matches_direct_runner(repo_root: Path):
    os.environ["FLTA_REPO"] = str(repo_root)
    from app.config import Settings, override_settings
    override_settings(Settings())

    from app.models.round import RoundConfig
    from app.services.harness import HarnessService
    from flta_eval import datasets
    from flta_eval.runners import RunSpec

    cfg = RoundConfig(
        n_rounds=5, n_instances=3, noise_multiplier=1.1, clip_norm=1.0,
        client_steps=4, client_batch_size=32,
        threat_profile="honest-but-curious-server",
    )
    dashboard_spec = HarnessService()._spec(cfg)

    n_pods = int(datasets.load_partition(repo_root / "data")["n_pods"])
    direct_spec = RunSpec(
        sq="dashboard", repo_root=repo_root, n_partition_pods=n_pods, n_silos=3,
        n_rounds=5, client_steps=4, client_batch_size=32, clip_norm=1.0,
        noise_multiplier=1.1, threat_profile="honest-but-curious-server",
    )

    assert dashboard_spec.config_hash() == direct_spec.config_hash(), (
        "dashboard and direct runner disagree on the canonical config — they "
        "would produce different results, violating single-source-of-truth"
    )
    assert dashboard_spec.derived_namespace() == direct_spec.derived_namespace()
    # And the silo topology the dashboard exposes is the pinned paper split.
    assert dashboard_spec.silo_plan().silo_sizes == direct_spec.silo_plan().silo_sizes
