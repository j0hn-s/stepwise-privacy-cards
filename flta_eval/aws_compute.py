"""Turnkey AWS compute for the paper-scale experiment campaign.

The local Mac proved unreliable for the multi-hour campaign (intermittent Ray
startup hangs). This launches a clean, high-core Linux instance that runs the
**parallel, hang-resilient** campaign (`scripts/parallel_sq5.py`) — seeds in
parallel, each OS-killable on stall — pins the environment from `requirements.lock`,
uploads results to S3, and self-terminates. It reuses the VPC/SG/IAM/key/budget
scaffold from `flta_eval.tee.aws` (run `make tee-scaffold APPLY=1` once).

    python -m flta_eval.aws_compute cost-estimate
    python -m flta_eval.aws_compute up     --apply   # launch + run + upload + self-terminate
    python -m flta_eval.aws_compute status
    python -m flta_eval.aws_compute fetch             # download results from S3
    python -m flta_eval.aws_compute down   --apply    # terminate (if still up)

Everything is dry-run until `--apply`. Cost ≈ a few £ for the campaign (a c7i.8xlarge
is ~£1.2/h and the parallel campaign is a few hours). The AWS calls mirror the
proven `tee.aws` patterns but, like the Nitro path, are validated on first run.

Env: FLTA_TEE_REPO_URL (git clone URL — required), FLTA_COMPUTE_INSTANCE_TYPE
(default c7i.8xlarge), FLTA_COMPUTE_SEEDS (default 5), FLTA_COMPUTE_WORKERS
(default 8), FLTA_COMPUTE_BUCKET (default flta-compute-<account>).
"""

from __future__ import annotations

import argparse
import base64
import json
import os
from dataclasses import replace

from flta_eval.tee import aws as teeaws

# On-demand £/h (eu-west-1, approximate) for compute-optimised instances.
COMPUTE_PRICE_GBP = {
    "c7i.4xlarge": 0.72, "c7i.8xlarge": 1.43, "c7i.12xlarge": 2.14, "c7i.16xlarge": 2.86,
    "c6i.8xlarge": 1.36, "m7i.8xlarge": 1.60,
}


def _cfg() -> teeaws.Cfg:
    """Reuse the TEE scaffold's network/IAM/budget, override the instance type."""
    cfg = teeaws.Cfg.load()
    return replace(cfg, instance_type=os.environ.get("FLTA_COMPUTE_INSTANCE_TYPE", "c7i.8xlarge"))


def _bucket(cfg: teeaws.Cfg, account: str) -> str:
    return os.environ.get("FLTA_COMPUTE_BUCKET", f"flta-compute-{account}")


def cost_estimate(cfg: teeaws.Cfg, hours: float) -> dict:
    rate = COMPUTE_PRICE_GBP.get(cfg.instance_type, 1.5)
    compute = rate * hours
    ebs = 0.08 * (cfg.ebs_gb / 30.0) * (hours / 24.0) * 30  # rough gp3 month-fraction
    total = compute + ebs
    return {"instance_type": cfg.instance_type, "region": cfg.region, "hours": hours,
            "rate_gbp_per_hour": rate, "compute_gbp": round(compute, 2),
            "estimated_total_gbp": round(total, 2), "budget_ceiling_gbp": cfg.budget_gbp,
            "note": "parallel campaign is a few hours; seeds run concurrently."}


def _user_data(cfg: teeaws.Cfg, bucket: str, seeds: int, workers: int,
               n_partition_pods: int) -> str:
    """Cloud-init: pin env from requirements.lock, prepare data, run the parallel
    campaign, upload results to S3, then self-terminate (shutdown=terminate)."""
    repo = cfg.repo_url or "<set FLTA_TEE_REPO_URL>"
    run = cfg.run_id
    return "\n".join([
        "#!/bin/bash", "set -xe",
        "exec > /var/log/flta-campaign.log 2>&1",
        "dnf install -y python3.11 python3.11-pip git || yum install -y python3.11 python3.11-pip git",
        "mkdir -p /opt/flta && cd /opt/flta",
        f"git clone {repo} repo && cd repo",
        "python3.11 -m venv .venv",
        # Pin the exact environment, then install the local package without deps.
        ".venv/bin/pip install --upgrade pip",
        ".venv/bin/pip install -r requirements.lock",
        ".venv/bin/pip install -e . --no-deps",
        # Prepare data at paper scale, then run the parallel campaign.
        f".venv/bin/python scripts/prepare.py --n-partition-pods {n_partition_pods} || true",
        f"FLTA_DEVICE=cpu .venv/bin/python scripts/parallel_sq5.py "
        f"--seeds {seeds} --workers {workers} --paper-scale --per-seed-timeout-min 20 || true",
        # Upload everything that matters.
        f"aws s3 cp results/sq5 s3://{bucket}/{run}/results/sq5 --recursive || true",
        f"aws s3 cp logs s3://{bucket}/{run}/logs --recursive || true",
        f"aws s3 cp /var/log/flta-campaign.log s3://{bucket}/{run}/ || true",
        f"echo done > /opt/flta/DONE && aws s3 cp /opt/flta/DONE s3://{bucket}/{run}/ || true",
        # self-terminate (instance launched with shutdown-behaviour=terminate)
        "shutdown -h +1",
    ])


def ensure_bucket(cfg: teeaws.Cfg, bucket: str) -> None:
    sess = teeaws._sess(cfg)
    s3 = sess.client("s3")
    try:
        s3.head_bucket(Bucket=bucket)
        print("  S3 bucket exists:", bucket)
    except Exception:
        kw = {"Bucket": bucket}
        if cfg.region != "us-east-1":
            kw["CreateBucketConfiguration"] = {"LocationConstraint": cfg.region}
        s3.create_bucket(**kw)
        print("  created S3 bucket:", bucket)
    # Grant the reused instance role write access to this bucket (inline policy).
    iam = sess.client("iam")
    iam.put_role_policy(RoleName=cfg.iam_role, PolicyName="flta-compute-s3",
        PolicyDocument=json.dumps({"Version": "2012-10-17", "Statement": [{
            "Effect": "Allow", "Action": ["s3:PutObject", "s3:GetObject", "s3:ListBucket"],
            "Resource": [f"arn:aws:s3:::{bucket}", f"arn:aws:s3:::{bucket}/*"]}]}))
    print("  attached S3 write policy to role", cfg.iam_role)


def up(cfg: teeaws.Cfg, apply: bool, seeds: int, workers: int, n_partition_pods: int) -> None:
    est = cost_estimate(cfg, hours=6.0)
    print(f"up — {cfg.instance_type} ({COMPUTE_PRICE_GBP.get(cfg.instance_type, '?')} £/h) runs the "
          f"parallel campaign: {seeds} seeds × {workers} workers, paper scale, then uploads to S3 "
          f"and self-terminates. Est £{est['estimated_total_gbp']}/run.")
    if not cfg.repo_url:
        print("  NOTE: set FLTA_TEE_REPO_URL to your repo's clone URL so the host can fetch the harness.")
    if not apply:
        print("DRY-RUN: nothing launched. Re-run with --apply (after `make tee-scaffold APPLY=1`).")
        return

    sess = teeaws._sess(cfg)
    ec2 = sess.client("ec2"); ssm = sess.client("ssm"); cw = sess.client("cloudwatch")
    account = sess.client("sts").get_caller_identity()["Account"]
    bucket = _bucket(cfg, account)
    ensure_bucket(cfg, bucket)

    existing = teeaws._find_instance(ec2, cfg)
    if existing and existing["State"]["Name"] in ("pending", "running"):
        print("  reusing running instance", existing["InstanceId"]); return

    sgs = ec2.describe_security_groups(Filters=[*teeaws._tag_filter(cfg),
          {"Name": "group-name", "Values": [cfg.security_group]}])["SecurityGroups"]
    subs = ec2.describe_subnets(Filters=teeaws._tag_filter(cfg))["Subnets"]
    if not sgs or not subs:
        raise SystemExit("run `make tee-scaffold APPLY=1` first (no SG/subnet found)")
    # Amazon Linux 2023 x86_64 (python3.11 available).
    ami = ssm.get_parameter(Name="/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64")["Parameter"]["Value"]

    inst_id = ec2.run_instances(
        ImageId=ami, InstanceType=cfg.instance_type, MinCount=1, MaxCount=1,
        KeyName=cfg.key_name, SecurityGroupIds=[sgs[0]["GroupId"]], SubnetId=subs[0]["SubnetId"],
        IamInstanceProfile={"Name": cfg.iam_role},
        InstanceInitiatedShutdownBehavior="terminate",
        BlockDeviceMappings=[{"DeviceName": "/dev/xvda",
                              "Ebs": {"VolumeSize": max(cfg.ebs_gb, 40), "VolumeType": "gp3", "DeleteOnTermination": True}}],
        UserData=base64.b64encode(_user_data(cfg, bucket, seeds, workers, n_partition_pods).encode()).decode(),
        TagSpecifications=teeaws._tagspec(cfg, "instance", f"flta-compute-{cfg.run_id}"),
    )["Instances"][0]["InstanceId"]
    print("  launching", inst_id, "…"); ec2.get_waiter("instance_running").wait(InstanceIds=[inst_id])
    # Backstop idle auto-terminate (in case the campaign exits abnormally before shutdown).
    cw.put_metric_alarm(AlarmName=f"flta-compute-idle-{inst_id}", AlarmDescription="auto-terminate idle compute host",
        Namespace="AWS/EC2", MetricName="CPUUtilization", Statistic="Average", Period=300,
        EvaluationPeriods=6, Threshold=3.0, ComparisonOperator="LessThanThreshold",
        Dimensions=[{"Name": "InstanceId", "Value": inst_id}],
        AlarmActions=[f"arn:aws:automate:{cfg.region}:ec2:terminate"])
    print(f"\n  instance {inst_id} is up and running the campaign (~hours). Progress:")
    print(f"    aws ssm start-session --target {inst_id} --region {cfg.region}  # then: tail -f /var/log/flta-campaign.log")
    print(f"  Results upload to s3://{bucket}/{cfg.run_id}/ ; then it self-terminates.")
    print(f"  When `python -m flta_eval.aws_compute fetch` shows a DONE marker, run `down --apply` if still up.")


def fetch(cfg: teeaws.Cfg, dest: str) -> None:
    sess = teeaws._sess(cfg)
    account = sess.client("sts").get_caller_identity()["Account"]
    bucket = _bucket(cfg, account)
    s3 = sess.client("s3")
    prefix = f"{cfg.run_id}/"
    os.makedirs(dest, exist_ok=True)
    n = 0
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            rel = obj["Key"][len(prefix):]
            if not rel:
                continue
            target = os.path.join(dest, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            s3.download_file(bucket, obj["Key"], target)
            n += 1
    done = os.path.exists(os.path.join(dest, "DONE"))
    print(f"fetched {n} objects from s3://{bucket}/{prefix} → {dest} "
          f"({'campaign DONE' if done else 'campaign may still be running'})")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command", choices=["cost-estimate", "up", "status", "fetch", "down"])
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--hours", type=float, default=6.0)
    ap.add_argument("--seeds", type=int, default=int(os.environ.get("FLTA_COMPUTE_SEEDS", "5")))
    ap.add_argument("--workers", type=int, default=int(os.environ.get("FLTA_COMPUTE_WORKERS", "8")))
    ap.add_argument("--n-partition-pods", type=int, default=100)
    ap.add_argument("--dest", default="./aws_results")
    args = ap.parse_args()
    cfg = _cfg()
    if args.command == "cost-estimate":
        print(json.dumps(cost_estimate(cfg, hours=args.hours), indent=2))
    elif args.command == "up":
        up(cfg, args.apply, args.seeds, args.workers, args.n_partition_pods)
    elif args.command == "status":
        teeaws.status(cfg)
    elif args.command == "fetch":
        fetch(cfg, args.dest)
    elif args.command == "down":
        teeaws.down(cfg, args.apply)


if __name__ == "__main__":
    main()
