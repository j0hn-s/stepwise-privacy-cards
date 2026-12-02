"""Parallel, hang-resilient SQ-5 multi-seed campaign.

Why this exists: the serial in-process campaign wedged repeatedly on an
intermittent Ray *startup* hang that the in-process SIGALRM watchdog could not
kill (Ray resets the signal handler). This orchestrator runs each seed in its own
**process group** (`start_new_session=True`) so a wedged `ray.init` can be killed
with `os.killpg` — which always works — and retried. Seeds run concurrently (Ray
clusters are isolated per process; concurrency was proven safe once the metrics
agent was disabled), so on a multi-core box the wall-clock is roughly one seed
rather than N.

Each seed subprocess is `scripts/run_sq.py sq5 --paper-scale --seed S`, which
writes a `results/sq5/scalar_vs_stepwise__SQ-5__*.json` record. When all seeds have
a fresh record, we read them back (matched by `master_seed`) and write the same
multi-seed summary `scripts/multi_seed_sq5.py` produces, so downstream + the paper
are unchanged.

    python scripts/parallel_sq5.py --seeds 3 --workers 3 --paper-scale

Tunables: --workers (concurrent seeds; size to cores/4), --per-seed-timeout-min
(stall = no log write for this long → kill + retry), --max-retries.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))


def _latest_record_for_seed(seed: int, after_ts: float) -> dict | None:
    """Newest results/sq5 SQ-5 record with this master_seed, modified after start."""
    best, best_mtime = None, after_ts
    for p in (REPO_ROOT / "results" / "sq5").glob("scalar_vs_stepwise__SQ-5__*.json"):
        if p.stat().st_mtime < after_ts:
            continue
        try:
            rec = json.loads(p.read_text())
        except Exception:
            continue
        if (rec.get("config", {}) or {}).get("master_seed") == seed:
            if p.stat().st_mtime >= best_mtime:
                best, best_mtime = rec, p.stat().st_mtime
    return best


def _per_seed_from_record(seed: int, rec: dict) -> dict:
    r = rec["result"]
    return {
        "seed": seed,
        "config_hash": rec.get("config", {}).get("config_hash_sha256"),
        "rows": r["rows"],
        "scalar_order_by_epsilon": r["scalar_order_by_epsilon"],
        "empirical_order_by_worst_tpr": r["empirical_order_by_worst_tpr"],
        "orderings_agree": r["orderings_agree"],
        "disagreement_supported": r["disagreement_supported"],
        "verdict": r["verdict"],
        "swapped_pairs": r["swapped_pairs"],
    }


def _launch(seed: int, paper_scale: bool, logdir: Path,
            extra: list[str] | None = None) -> tuple[subprocess.Popen, Path, float]:
    log = logdir / f"sq5_seed_{seed}.log"
    cmd = [sys.executable, "scripts/run_sq.py", "sq5", "--seed", str(seed)]
    if paper_scale:
        cmd.append("--paper-scale")
    cmd += extra or []
    env = {**os.environ, "FLTA_DEVICE": "cpu"}
    fh = open(log, "w")
    # start_new_session=True → own process group, so os.killpg kills it + its Ray.
    proc = subprocess.Popen(cmd, cwd=str(REPO_ROOT), env=env, stdout=fh, stderr=fh,
                            start_new_session=True)
    proc._logfh = fh  # keep handle alive
    return proc, log, time.time()


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--base-seed", type=int, default=20260525)
    ap.add_argument("--workers", type=int, default=3, help="concurrent seeds (≈ cores/4)")
    ap.add_argument("--paper-scale", action="store_true")
    ap.add_argument("--per-seed-timeout-min", type=float, default=15.0,
                    help="stall = no log write for this many minutes → kill + retry")
    ap.add_argument("--max-retries", type=int, default=3)
    ap.add_argument("--n-rounds", type=int, default=None, help="forward to run_sq.py (e.g. for a fast test)")
    ap.add_argument("--client-steps", type=int, default=None, help="forward to run_sq.py")
    args = ap.parse_args()

    extra: list[str] = []
    if args.n_rounds is not None:
        extra += ["--n-rounds", str(args.n_rounds)]
    if args.client_steps is not None:
        extra += ["--client-steps", str(args.client_steps)]

    logdir = REPO_ROOT / "logs"
    logdir.mkdir(exist_ok=True)
    seeds = [args.base_seed + i for i in range(args.seeds)]
    stall_s = args.per_seed_timeout_min * 60.0
    t_campaign = time.time()

    pending = list(seeds)             # seeds awaiting a (re)launch slot
    attempts: dict[int, int] = {s: 0 for s in seeds}
    running: dict[int, dict] = {}     # seed -> {proc, log, start}
    done: dict[int, dict] = {}        # seed -> per_seed dict
    failed: list[int] = []

    print(f"[parallel-sq5] {args.seeds} seeds, {args.workers} workers, "
          f"{'paper' if args.paper_scale else 'tutorial'} scale, stall={args.per_seed_timeout_min}min")

    def requeue(seed: str, why: str) -> None:
        if attempts[seed] < args.max_retries:
            print(f"[parallel-sq5] seed {seed} {why}; will retry ({attempts[seed]}/{args.max_retries})")
            pending.append(seed)
        else:
            print(f"[parallel-sq5] seed {seed} FAILED after {args.max_retries} retries ({why})")
            failed.append(seed)

    while pending or running:
        # fill free worker slots
        while pending and len(running) < args.workers:
            seed = pending.pop(0)
            attempts[seed] += 1
            proc, log, start = _launch(seed, args.paper_scale, logdir, extra)
            running[seed] = {"proc": proc, "log": log, "start": start}
            print(f"[parallel-sq5] launched seed {seed} (attempt {attempts[seed]}) pid {proc.pid}")

        time.sleep(15)
        now = time.time()
        for seed, st in list(running.items()):
            proc = st["proc"]
            if proc.poll() is not None:                  # exited
                rec = _latest_record_for_seed(seed, st["start"])
                running.pop(seed)
                if proc.returncode == 0 and rec is not None:
                    done[seed] = _per_seed_from_record(seed, rec)
                    print(f"[parallel-sq5] seed {seed} DONE ({(now-st['start'])/60:.1f} min) "
                          f"supported={done[seed]['disagreement_supported']}")
                else:
                    requeue(seed, "exited without record")
                continue
            try:                                         # alive — stall check
                last = st["log"].stat().st_mtime
            except OSError:
                last = st["start"]
            if now - last > stall_s:
                print(f"[parallel-sq5] seed {seed} STALLED ({(now-last)/60:.1f} min no output) — killing")
                _kill_group(proc)
                running.pop(seed)
                requeue(seed, "stalled")

    # ── aggregate ──────────────────────────────────────────────────────────────
    per_seed = [done[s] for s in seeds if s in done]
    if not per_seed:
        print("[parallel-sq5] no seeds completed; see logs/.")
        sys.exit(1)
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    from multi_seed_sq5 import _write_summary  # noqa: E402

    class _Args:  # _write_summary expects args.seeds / args.base_seed / args.paper_scale
        seeds = args.seeds
        base_seed = args.base_seed
        paper_scale = args.paper_scale
    scale = "paper" if args.paper_scale else "tutorial"
    record, out_path = _write_summary(per_seed, _Args, scale, time.time() - t_campaign, partial=False)
    res = record["result"]
    print(f"\n== Parallel SQ-5 summary ({len(per_seed)}/{args.seeds} seeds, {scale}) ==")
    print(f"  scalar ε ordering:   {res['scalar_ordering_by_epsilon']}")
    print(f"  modal empirical:     {res['modal_empirical_ordering']} ({res['n_seeds_modal_empirical']}/{len(per_seed)})")
    print(f"  disagreement supported (disjoint CIs): {res['n_seeds_disagreement_supported']}/{len(per_seed)} seeds")
    if failed:
        print(f"  WARNING: seeds failed after retries: {failed}")
    print(f"  wall: {(time.time()-t_campaign)/60:.1f} min | record: {out_path.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
