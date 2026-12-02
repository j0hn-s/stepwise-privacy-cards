#!/usr/bin/env bash
# Overnight paper-scale campaign — runs detached from any editor/SSH session.
#
# Runs the remaining Ray jobs SERIALLY (one Flower simulation at a time), in
# priority order, each logged. Safe to start while the single-seed SQ-5 probe is
# still running: it waits for that to finish first so there is no CPU contention.
#
# Launch it so it survives the terminal closing AND keeps the Mac awake:
#
#     mkdir -p logs
#     nohup caffeinate -i bash scripts/overnight_campaign.sh \
#         > logs/overnight_$(date +%Y%m%d_%H%M).log 2>&1 &
#     disown
#
#   - `nohup` + `disown`  → survives closing the terminal / VS Code / SSH.
#   - `caffeinate -i`     → stops the Mac idle-sleeping mid-run (keep it plugged in;
#                           on a laptop, also avoid closing the lid on battery).
#   - tail the log:  tail -f logs/overnight_*.log
#   - stop everything:  pkill -f multi_seed_sq5; pkill -f 'run_sq.py'
#
# Tunables (env): SEEDS (multi-seed count, default 5), BASE_SEED (default 20260525).
# With Ray reuse (keep_initialised) each SQ-5 seed is ~5 h at paper scale, so SEEDS=5
# is ~25 h and SEEDS=3 ~15 h (multi_seed writes its summary after EVERY seed, so a
# partial run still leaves a usable record; the first seed gives the disjoint-CI
# verdict in ~5 h). sq1d / sq7 (~5 h each) follow if time. The watchdog
# (FLTA_SIM_TIMEOUT) self-heals a stalled sim, so this is safe to leave unattended.

set -uo pipefail
cd "$(dirname "$0")/.."          # repo root
export FLTA_DEVICE=cpu           # Ray workers: CPU (MPS deadlocks in workers)

SEEDS="${SEEDS:-5}"
BASE_SEED="${BASE_SEED:-20260525}"
mkdir -p logs
MASTER="logs/overnight_campaign.status"

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$MASTER"; }

run_step() {            # run_step <name> <logfile> <cmd...>
  local name="$1" logf="$2"; shift 2
  log "START  $name  → $logf"
  local t0=$(date +%s)
  if "$@" > "$logf" 2>&1; then
    log "OK     $name  ($(( ($(date +%s) - t0) / 60 )) min)"
  else
    log "FAILED $name (exit $?) — continuing to next step; see $logf"
  fi
}

log "=== overnight campaign begin (SEEDS=$SEEDS, base=$BASE_SEED) ==="

# 1) Wait for the interactive single-seed SQ-5 probe to finish (no concurrency).
if pgrep -f "run_sq.py sq5" >/dev/null 2>&1; then
  log "waiting for the in-flight 'run_sq.py sq5' probe to finish before starting…"
  while pgrep -f "run_sq.py sq5" >/dev/null 2>&1; do sleep 60; done
  log "probe finished; starting campaign."
fi

# 2) Headline: SQ-5 ordering stability across seeds (writes summary per seed).
run_step "sq5-multiseed" "logs/sq5_multiseed.log" \
  .venv/bin/python scripts/multi_seed_sq5.py --seeds "$SEEDS" --base-seed "$BASE_SEED" --paper-scale

# 3) Subject-MIA at paper scale (the run that previously hung on the metrics agent).
run_step "sq1d" "logs/sq1d.log" \
  .venv/bin/python scripts/run_sq.py sq1d --paper-scale

# 4) Device-heterogeneity at paper scale (arm-specific ε now in place).
run_step "sq7" "logs/sq7.log" \
  .venv/bin/python scripts/run_sq.py sq7 --paper-scale --apply-device-profiles

log "=== overnight campaign complete ==="
