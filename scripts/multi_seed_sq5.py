"""SQ-5 multi-seed ordering stability — over the canonical runner.

The paper's central empirical claim (C4): ranking the three operating points
(Loose / Default / Tight) by scalar ε disagrees with ranking them by empirical
worst-record TPR. A reviewer will ask whether that disagreement is robust to
seed or a one-seed coincidence. This script answers that by running the
**canonical** SQ-5 runner (`flta_eval.runners.sq5_scalar.run_sq5_scalar`) under
N seeds and recording ordering stability.

It is a *thin wrapper over the runner* — every seed therefore uses the exact
cross-silo topology (50/30/20), the per-silo Opacus PRV ε, T=200, and the
`measure_per_record` shadow pool that SQ-1a uses, so a multi-seed record is the
same computation as the single-seed records the runner/dashboard/notebooks
produce (the replicability spine, DASHBOARD_DESIGN §6). The old standalone
implementation (flat 100-pod layout, T=15, RDP ε) has been removed — it
disagreed with the rest of the harness.

Outputs:
    results/sq5/multi_seed__N{N}__<scale>__<timestamp>.json

Each seed also writes its own per-seed SQ-5 record via the runner. The summary
carries: per-seed (ε, worst-TPR, CI) per config; per-seed verdict from
`assess_orderings` (disagreement only counts as supported when the swapped
configs' worst-TPR CIs are disjoint); the fraction of seeds with a *supported*
disagreement; and per-config worst-TPR mean ± SEM across seeds.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from flta_eval.audit import config_hash, git_commit, now_utc
from flta_eval.runners import RunSpec
from flta_eval.runners.sq5_scalar import run_sq5_scalar


def run_one_seed(seed: int, paper_scale: bool) -> dict:
    """Run the canonical SQ-5 runner at one seed; return its result block."""
    spec = RunSpec(sq="sq5", repo_root=REPO_ROOT, master_seed=seed, paper_scale=paper_scale)
    out = run_sq5_scalar(spec)
    res = out.record["result"]
    return {
        "seed": seed,
        "config_hash": out.record["config_hash_sha256"],
        "rows": res["rows"],
        "scalar_order_by_epsilon": res["scalar_order_by_epsilon"],
        "empirical_order_by_worst_tpr": res["empirical_order_by_worst_tpr"],
        "orderings_agree": res["orderings_agree"],
        "disagreement_supported": res["disagreement_supported"],
        "verdict": res["verdict"],
        "swapped_pairs": res["swapped_pairs"],
    }


def _write_summary(per_seed, args, scale, elapsed, *, partial):
    """Build + write the multi-seed summary for the seeds completed so far.

    Stable filename (no timestamp) so repeated calls overwrite in place — the
    record always reflects the seeds done to date, which makes an interrupted
    overnight run safe. Returns (record, out_path)."""
    labels = [r["label"] for r in per_seed[0]["rows"]]
    by_label = {lab: [] for lab in labels}
    eps_by_label = {lab: [] for lab in labels}
    for o in per_seed:
        for r in o["rows"]:
            by_label[r["label"]].append(r["worst_record_tpr_at_fpr"])
            eps_by_label[r["label"]].append(r["analytic_epsilon"])
    aggregates = {}
    for lab in labels:
        arr = np.array(by_label[lab])
        aggregates[lab] = {
            "mean_worst_tpr": float(arr.mean()),
            "std_worst_tpr": float(arr.std(ddof=1)) if len(arr) > 1 else 0.0,
            "sem_worst_tpr": float(arr.std(ddof=1) / np.sqrt(len(arr))) if len(arr) > 1 else 0.0,
            "min_worst_tpr": float(arr.min()),
            "max_worst_tpr": float(arr.max()),
            "mean_epsilon": float(np.mean(eps_by_label[lab])),
        }

    empirical_orders = [tuple(o["empirical_order_by_worst_tpr"]) for o in per_seed]
    modal_order = max(set(empirical_orders), key=empirical_orders.count)
    n_modal = empirical_orders.count(modal_order)
    n_supported = sum(1 for o in per_seed if o["disagreement_supported"])
    n_disagree = sum(1 for o in per_seed if not o["orderings_agree"])
    n_done = len(per_seed)

    config = {
        "n_seeds_requested": args.seeds, "n_seeds_completed": n_done,
        "base_seed": args.base_seed, "paper_scale": args.paper_scale,
        "runner": "flta_eval.runners.sq5_scalar.run_sq5_scalar",
        "per_seed_config_hashes": [o["config_hash"] for o in per_seed],
    }
    config["config_hash_sha256"] = config_hash(config)

    record = {
        "schema_version": "1.0",
        "attack": "scalar_vs_stepwise.multi_seed",
        "variant": f"SQ-5-multi__{scale}",
        "threat_profile": "honest-but-curious-server",
        "dataset": {"name": "bloodmnist"},
        "config": config,
        "seed_namespace": "sq5.multi_seed.bloodmnist.v2",
        "harness_commit": git_commit(),
        "result": {
            "partial": partial,
            "per_seed": per_seed,
            "per_config_aggregates": aggregates,
            "scalar_ordering_by_epsilon": per_seed[0]["scalar_order_by_epsilon"],
            "modal_empirical_ordering": list(modal_order),
            "n_seeds_modal_empirical": n_modal,
            "n_seeds_orderings_disagree": n_disagree,
            "n_seeds_disagreement_supported": n_supported,
            "disagreement_supported_fraction": n_supported / n_done,
            "headline": (
                f"scalar-ε ordering vs empirical ordering disagree with disjoint CIs on "
                f"{n_supported}/{n_done} seeds; empirical ordering stable on "
                f"{n_modal}/{n_done}."
            ),
            "total_elapsed_seconds": round(elapsed, 2),
        },
        "timestamp_utc": now_utc(),
    }
    out_dir = REPO_ROOT / "results" / "sq5"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"multi_seed__N{args.seeds}__{scale}__base{args.base_seed}.json"
    out_path.write_text(json.dumps(record, indent=2))
    return record, out_path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--base-seed", type=int, default=20260525)
    ap.add_argument("--paper-scale", action="store_true",
                    help="paper statistical budget per seed (n_shadow=128, n_targets=60) — slow.")
    args = ap.parse_args()

    scale = "paper" if args.paper_scale else "tutorial"
    print(f"SQ-5 multi-seed over the canonical runner: {args.seeds} seeds, {scale} scale.")

    out_dir = REPO_ROOT / "results" / "sq5"
    out_dir.mkdir(parents=True, exist_ok=True)

    per_seed = []
    t_start = time.time()
    for i in range(args.seeds):
        seed = args.base_seed + i
        t0 = time.time()
        out = run_one_seed(seed, args.paper_scale)
        elapsed = time.time() - t0
        print(f"  seed {seed}: scalar={out['scalar_order_by_epsilon']} "
              f"empirical={out['empirical_order_by_worst_tpr']} "
              f"supported={out['disagreement_supported']} ({elapsed:.0f}s)")
        per_seed.append(out)
        # Write the summary after EVERY seed so a long (overnight) run that is
        # interrupted still leaves a usable multi-seed record for the seeds done
        # so far. A stable filename (no timestamp) means each write overwrites the
        # previous, so the file always reflects the seeds completed to date.
        record, out_path = _write_summary(
            per_seed, args, scale, time.time() - t_start, partial=(i + 1 < args.seeds))

    res = record["result"]
    print()
    print(f"== Multi-seed SQ-5 summary (N={len(per_seed)}/{args.seeds}, {scale}) ==")
    print(f"  Scalar-ε ordering:        {res['scalar_ordering_by_epsilon']}")
    print(f"  Modal empirical ordering: {res['modal_empirical_ordering']}  "
          f"({res['n_seeds_modal_empirical']}/{len(per_seed)} seeds)")
    print(f"  Disagreement statistically supported (disjoint CIs): "
          f"{res['n_seeds_disagreement_supported']}/{len(per_seed)} seeds")
    print(f"  Per-config worst-TPR (mean ± SEM across seeds):")
    for lab, a in res["per_config_aggregates"].items():
        print(f"    {lab:8s} ε≈{a['mean_epsilon']:6.2f}  TPR {a['mean_worst_tpr']:.4f} "
              f"± {a['sem_worst_tpr']:.4f}  [min {a['min_worst_tpr']:.4f}, "
              f"max {a['max_worst_tpr']:.4f}]")
    print(f"  Total elapsed: {res['total_elapsed_seconds']/60:.1f} min")
    print(f"  Record: {out_path.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
