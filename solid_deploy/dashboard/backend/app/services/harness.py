"""FL training orchestration for the dashboard.

This service runs the **same** cross-silo pipeline as the notebooks and
`make eval` by going through `flta_eval.runners` — silo topology, per-example
DP-SGD, sample-weighted FedAvg, and the coordinator hash chain. It never
re-implements training, so a discrepancy between the dashboard and `make eval`
is a bug, not a different code path (DASHBOARD_DESIGN §6).

The variable panel's "instance count" maps to the number of silos, so sliding it
reshapes the real cross-silo topology (the pinned paper split is 50/30/20). The
interactive run uses the user's `n_rounds`; the "reproduce paper figure" action
(paper scale) is a separate, job-queued path.
"""

from __future__ import annotations

import time
from typing import Iterator

from app.config import Settings, get_settings
from app.models.round import RoundConfig, RoundResult, RoundStepRecord


class HarnessService:
    def __init__(self, settings: Settings | None = None) -> None:
        self._s = settings or get_settings()

    def _spec(self, config: RoundConfig):
        """Build a RunSpec from the dashboard config. `n_instances` is the silo
        count; `n_partition_pods` comes from the prepared partition so the silo
        sizes are the real deployment split."""
        from flta_eval import datasets
        from flta_eval.runners import RunSpec

        manifest = datasets.load_partition(self._s.repo_root / "data")
        n_pods = int(manifest["n_pods"])
        return RunSpec(
            sq="dashboard",
            repo_root=self._s.repo_root,
            n_partition_pods=n_pods,
            n_silos=config.n_instances,
            n_rounds=config.n_rounds,
            client_steps=config.client_steps,
            client_batch_size=config.client_batch_size,
            clip_norm=config.clip_norm,
            noise_multiplier=config.noise_multiplier,
            secure_aggregation=config.secure_aggregation,
            threat_profile=config.threat_profile,
        )

    def run_rounds(self, config: RoundConfig) -> RoundResult:
        """Run the user-configured cross-silo FL end-to-end via the shared
        runner, commit the coordinator hash chain, and summarise."""
        from flta_eval.runners import train_release
        from flta_eval.runners.chain import chain_dir_for, commit_rounds_to_chain

        spec = self._spec(config)
        t0 = time.monotonic()
        rel = train_release(spec)
        blocks = commit_rounds_to_chain(spec, rel)
        duration = (time.monotonic() - t0) * 1000.0

        records = rel.round_records
        if not records:
            return RoundResult(round_index=0, sampled_pod_ids=[], test_accuracy=None)
        last = records[-1]
        analytic = spec.analytic_epsilon()
        return RoundResult(
            round_index=last.round_index,
            sampled_pod_ids=last.sampled_clients,
            test_accuracy=last.test_accuracy,
            per_step=[RoundStepRecord(
                step="aggregate",
                description=(
                    f"Cross-silo run over silos {spec.silo_plan().silo_sizes} "
                    f"(sample-weighted FedAvg, per-example DP-SGD) in {duration:.0f}ms"
                ),
                payload={
                    "silo_sizes": spec.silo_plan().silo_sizes,
                    "n_rounds_completed": len(records),
                    "config_hash_sha256": spec.config_hash(),
                    "analytic_epsilon_worst_silo": analytic["epsilon_worst_silo"],
                    "chain_dir": str(chain_dir_for(spec).relative_to(spec.repo_root)),
                    "n_chain_blocks": len(blocks),
                    "rounds": [{"round_index": r.round_index,
                                "contributing_silos": r.sampled_clients,
                                "test_accuracy": r.test_accuracy}
                               for r in records],
                },
                duration_ms=duration,
            )],
        )

    def convergence(self, config: RoundConfig) -> dict:
        """Train the released model at the configured budget and return the
        per-round accuracy curve plus the worst-silo ε at a range of T, so the
        web app can show how the training budget (T, local steps) changes both
        utility and the DP cost. Same pipeline as `run_rounds` (train_release),
        so the curve is the real one — see scripts/convergence_probe.py."""
        from dataclasses import replace
        from flta_eval.runners import train_release

        spec = self._spec(config)
        rel = train_release(spec)
        accs = [float(r.test_accuracy) for r in rel.round_records]
        eps_by_T = {}
        for t in sorted({10, 20, 30, 50, 100, config.n_rounds}):
            if t <= config.n_rounds:
                eps_by_T[str(t)] = replace(spec, n_rounds=t).analytic_epsilon()["epsilon_worst_silo"]
        return {
            "silo_sizes": spec.silo_plan().silo_sizes,
            "n_rounds": config.n_rounds,
            "client_steps": config.client_steps,
            "noise_multiplier": config.noise_multiplier,
            "test_accuracy_per_round": accs,
            "worst_silo_epsilon_by_T": eps_by_T,
            "config_hash_sha256": spec.config_hash(),
        }

    def iter_round_steps(self, config: RoundConfig) -> Iterator[RoundStepRecord]:
        """Yield the seven inspection steps (DASHBOARD_DESIGN §5), populated from
        the real cross-silo run. The FL run blocks; a true per-phase streaming
        hook into the Flower strategy is a tracked follow-up."""
        spec = self._spec(config)
        yield RoundStepRecord(
            step="pod-read",
            description=f"Reading authorised pod slices across {config.n_instances} silo(s)",
            payload={"silo_sizes": spec.silo_plan().silo_sizes},
        )
        result = self.run_rounds(config)
        agg = result.per_step[0].payload if result.per_step else {}
        yield RoundStepRecord(
            step="local-training",
            description="Per-silo local SGD (per-example gradients)",
            payload={"client_steps": config.client_steps},
        )
        yield RoundStepRecord(
            step="dp-noise-clip",
            description=(f"Per-example DP-SGD: clip to {config.clip_norm}, "
                        f"Gaussian noise σ={config.noise_multiplier}"),
            payload={"clip_norm": config.clip_norm, "noise_multiplier": config.noise_multiplier,
                     "analytic_epsilon_worst_silo": agg.get("analytic_epsilon_worst_silo")},
        )
        yield RoundStepRecord(
            step="aggregate",
            description="Coordinator sample-weighted FedAvg over contributing silos",
            payload={"contributing_silos": result.sampled_pod_ids,
                     "silo_sizes": agg.get("silo_sizes")},
        )
        yield RoundStepRecord(
            step="rule-evaluation",
            description="Rule engine over the resulting card state",
            payload={},
        )
        yield RoundStepRecord(
            step="result-write",
            description="Audit-trailed config hash for this run",
            payload={"config_hash_sha256": agg.get("config_hash_sha256"),
                     "test_accuracy": result.test_accuracy},
        )
        yield RoundStepRecord(
            step="chain-block",
            description="Coordinator hash-chain blocks appended + verified",
            payload={"chain_dir": agg.get("chain_dir"), "n_chain_blocks": agg.get("n_chain_blocks")},
        )
