#!/usr/bin/env python3
"""Run a study-question runner at a chosen scale and report the result record.

Single entry point for both ad-hoc paper-scale runs and the `eval-paper` Make
target. Both the notebooks and the dashboard call the same `flta_eval.runners`,
so a record produced here is byte-identical (modulo timestamp) to one produced
interactively.

Examples:
    python scripts/run_sq.py sq1a --paper-scale
    python scripts/run_sq.py sq5  --paper-scale
    python scripts/run_sq.py sq7  --apply-device-profiles --silo-outage-rate 0.2
"""

from __future__ import annotations

import argparse
import json
import time
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

REPO = Path(__file__).resolve().parent.parent


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("sq", help="runner key, e.g. sq1a, sq5")
    ap.add_argument("--paper-scale", action="store_true",
                    help="use the paper statistical budget (n_shadow=128, n_targets=60)")
    ap.add_argument("--n-partition-pods", type=int, default=100)
    ap.add_argument("--n-silos", type=int, default=3)
    ap.add_argument("--n-rounds", type=int, default=200)
    ap.add_argument("--client-steps", type=int, default=8)
    ap.add_argument("--noise-multiplier", type=float, default=1.1)
    ap.add_argument("--clip-norm", type=float, default=1.0)
    ap.add_argument("--apply-device-profiles", action="store_true")
    ap.add_argument("--silo-outage-rate", type=float, default=0.0)
    ap.add_argument("--tee-mode", choices=["sim", "mock", "nitro"], default="sim",
                    help="SQ-6 attestation backend (sim/mock run locally; nitro needs the EC2 host)")
    ap.add_argument("--tee-enabled", action="store_true")
    ap.add_argument("--seed", type=int, default=20260603)
    args = ap.parse_args()

    from flta_eval.runners import RunSpec
    from flta_eval.runners.registry import load_runners

    runners = load_runners()
    if args.sq not in runners:
        raise SystemExit(f"unknown sq {args.sq!r}; available: {sorted(runners)}")

    spec = RunSpec(
        sq=args.sq,
        repo_root=REPO,
        n_partition_pods=args.n_partition_pods,
        n_silos=args.n_silos,
        n_rounds=args.n_rounds,
        client_steps=args.client_steps,
        noise_multiplier=args.noise_multiplier,
        clip_norm=args.clip_norm,
        apply_device_profiles=args.apply_device_profiles,
        silo_outage_rate=args.silo_outage_rate,
        tee_mode=args.tee_mode,
        tee_enabled=args.tee_enabled,
        master_seed=args.seed,
        paper_scale=args.paper_scale,
    )

    print(f"[{args.sq}] scale={'paper' if args.paper_scale else 'tutorial'} "
          f"pods={args.n_partition_pods} silos={spec.silo_plan().silo_sizes} "
          f"sigma={args.noise_multiplier} clip={args.clip_norm}")
    t0 = time.time()
    out = runners[args.sq](spec)
    dt = time.time() - t0
    print(f"[{args.sq}] done in {dt:.0f}s")
    print(f"[{args.sq}] record: {out.record_path}")
    print(json.dumps(out.record["result"], indent=2, default=str)[:1500])


if __name__ == "__main__":
    main()
