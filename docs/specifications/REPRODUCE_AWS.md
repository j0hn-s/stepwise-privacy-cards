# Reproducing the experiments — local tiers + turnkey AWS

The paper-scale empirical campaign (LiRA shadow pools) is CPU-heavy: ~hundreds of
full FL trainings per seed. This guide gives three reproduction tiers and a
turnkey AWS path, so a reviewer without a powerful machine can still reproduce the
results at a small, bounded cost.

## The environment is pinned

`requirements.lock` (a frozen `pip freeze` of the validated environment — incl.
`numpy==2.4.6`, `torch==2.12.0`, `flwr==1.30.0`, `ray==2.51.1`, `opacus==1.6.0`)
pins every dependency. Both the local and AWS paths install from it, so the
software stack is identical. (Results are bit-for-bit reproducible *within* a
platform; across platforms the BLAS backend can perturb the low-order digits — the
AWS run is internally consistent across its own seeds, which is what the multi-seed
claim needs.)

## Tier 1 — local, instant (any machine)

```bash
make integration          # 8/8: substrate + hash chain + a bit-for-bit reproducibility check
make dashboard-frontend   # explore the mechanism live at :5173
```
Confirms the harness + determinism in ~a minute. Not the paper numbers, but proves
the machinery and that a re-run reproduces.

## Tier 2 — local, paper scale (patience or cores)

```bash
make parallel-sq5 SEEDS=3 WORKERS=3        # seeds in parallel, each OS-killable on stall + retry
```
`scripts/parallel_sq5.py` runs each seed in its own process group, so a wedged Ray
startup (the failure that defeated the in-process watchdog) is killed with
`killpg` and retried — the campaign self-heals instead of hanging. Still
CPU-bound (~hours), but reliable and parallel. Size `WORKERS ≈ cores/4`.

## Tier 3 — turnkey AWS (the practical route to full paper scale)

A clean high-core Linux box runs the parallel campaign, uploads results to S3, and
self-terminates. **Cost ≈ £10** (a c7i.8xlarge at ~£1.43/h for a few hours);
budget alarm caps at £100.

```bash
# one-time (≈£0): the shared VPC/SG/IAM/key/budget scaffold
aws configure                              # creds + region eu-west-1
make tee-scaffold APPLY=1

export FLTA_TEE_REPO_URL=<your repo clone URL>   # so the host can fetch the harness
make compute-cost-estimate                 # preview (touches nothing)
make compute-up APPLY=1                     # launch + run + upload + self-terminate
make compute-status                         # instance id + state
#   …a few hours; watch via: aws ssm start-session --target <id> --region eu-west-1
#                            then: tail -f /var/log/flta-campaign.log
make compute-fetch                          # download results from S3 → ./aws_results (look for a DONE marker)
make compute-down APPLY=1                    # terminate if still up (it self-terminates on completion)
```

Tunables (env): `FLTA_COMPUTE_INSTANCE_TYPE` (default `c7i.8xlarge`),
`FLTA_COMPUTE_SEEDS` (default 5), `FLTA_COMPUTE_WORKERS` (default 8),
`FLTA_COMPUTE_BUCKET`.

### Manual fallback (if the cloud-init automation hiccups)

The AWS API calls mirror the proven `tee.aws` patterns but, like the Nitro path,
are first validated on your run. If the automated campaign doesn't start, SSM in
and run it by hand — the reliable path:

```bash
aws ssm start-session --target <instance-id> --region eu-west-1
sudo dnf install -y python3.11 python3.11-pip git
git clone $FLTA_TEE_REPO_URL repo && cd repo
python3.11 -m venv .venv && .venv/bin/pip install -r requirements.lock && .venv/bin/pip install -e . --no-deps
.venv/bin/python scripts/prepare.py --n-partition-pods 100
FLTA_DEVICE=cpu .venv/bin/python scripts/parallel_sq5.py --seeds 5 --workers 8 --paper-scale
aws s3 cp results/sq5 s3://<bucket>/<run>/results/sq5 --recursive
```

## Verifying a reproduction

Every result record carries a **config hash**. A reproduction is verified by
matching hashes, not eyeballing numbers: compare your `results/sq*/…json`
`config.config_hash_sha256` against the committed record (the dashboard's
Reproducibility panel lists them, and its config fingerprint shows when your
dialled-in knobs match). Determinism is checked by `make integration`'s
reproducibility step.

*Last updated: 2026-06-05.*
