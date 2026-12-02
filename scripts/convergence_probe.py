#!/usr/bin/env python3
"""Empirically ground the FL round count T.

T=20 was inherited from the old card and never justified. This probe trains the
released cross-silo model (weighted FedAvg, per-example DP-SGD) for many rounds
and logs test accuracy per round, plus the worst-silo analytic ε at a range of
T, so T can be chosen at the utility plateau against its DP cost — not picked
from a previous draft. Writes results/convergence_probe.json.
"""

from __future__ import annotations

import argparse
import json
import time
import warnings
from dataclasses import replace
from pathlib import Path

warnings.filterwarnings("ignore")
REPO = Path(__file__).resolve().parent.parent


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=80)
    ap.add_argument("--n-partition-pods", type=int, default=100)
    ap.add_argument("--n-silos", type=int, default=3)
    ap.add_argument("--noise-multiplier", type=float, default=1.1)
    ap.add_argument("--client-steps", type=int, default=2)
    ap.add_argument("--client-lr", type=float, default=0.05)
    ap.add_argument("--seed", type=int, default=20260603)
    args = ap.parse_args()

    from flta_eval.runners import RunSpec, train_release

    spec = RunSpec(
        sq="convergence", repo_root=REPO,
        n_partition_pods=args.n_partition_pods, n_silos=args.n_silos,
        n_rounds=args.rounds, noise_multiplier=args.noise_multiplier,
        client_steps=args.client_steps, client_lr=args.client_lr, master_seed=args.seed,
    )
    t0 = time.time()
    rel = train_release(spec)
    accs = [float(r.test_accuracy) for r in rel.round_records]

    # Privacy cost vs T (worst-silo ε) at candidate round counts.
    eps_by_T = {}
    for t in [10, 20, 30, 50, args.rounds]:
        if t <= args.rounds:
            eps_by_T[t] = replace(spec, n_rounds=t).analytic_epsilon()["epsilon_worst_silo"]

    out = {
        "rounds": args.rounds,
        "silo_sizes": spec.silo_plan().silo_sizes,
        "noise_multiplier": args.noise_multiplier,
        "test_accuracy_per_round": accs,
        "worst_silo_epsilon_by_T": eps_by_T,
        "seconds": time.time() - t0,
    }
    (REPO / "results").mkdir(exist_ok=True)
    (REPO / "results" / "convergence_probe.json").write_text(json.dumps(out, indent=2))

    print("silo sizes:", out["silo_sizes"])
    step = max(1, len(accs) // 20)
    for i in range(0, len(accs), step):
        print(f"  round {i:3d}: acc={accs[i]:.3f}")
    print(f"final (round {len(accs)-1}): acc={accs[-1]:.3f} in {out['seconds']:.0f}s")
    print("worst-silo ε by T:", {k: round(v, 2) for k, v in eps_by_T.items()})


if __name__ == "__main__":
    main()
