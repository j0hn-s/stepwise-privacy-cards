"""Scripted AWS provisioning for the SQ-6 Nitro-enclave ablation.

Run from a terminal (e.g. the VS Code integrated terminal). **Dry-run by
default** — commands print their plan and touch nothing until you pass
``--apply`` — so this cannot spend money by accident. Real boto3 calls are wired
(idempotent, tagged ``project=flta-tee``); ``--apply`` needs AWS credentials
(``aws configure``) and ``pip install boto3``.

    python -m flta_eval.tee.aws cost-estimate              # offline £-estimate, no AWS
    python -m flta_eval.tee.aws scaffold  --apply          # one-time, ~£0: VPC/subnet/SG/IAM/key/budget
    python -m flta_eval.tee.aws up        --apply [--spot] # launch the Nitro c5n.xlarge host
    python -m flta_eval.tee.aws status                     # describe the running host
    python -m flta_eval.tee.aws down      --apply          # terminate + snapshot + remove idle alarm

Cost controls (AWS_DEPLOYMENT.md §5): default-off, idempotent reuse, a 30-min
idle auto-stop CloudWatch alarm, an optional Spot variant, and a monthly budget
alarm at the agreed ceiling. `down` returns the deployment to £0.

After `up`, connect with SSM (no inbound SSH is opened):
    aws ssm start-session --target <instance-id> --region eu-west-1
On the host the user-data has installed nitro-cli + Docker; build the enclave
image into an .eif and run SQ-6 with tee_mode=nitro (see the printed next steps).
"""

from __future__ import annotations

import argparse
import base64
import json
import os
from dataclasses import dataclass

# Settled campaign parameters (AWS_DEPLOYMENT.md §9); override via FLTA_TEE_* env.
DEFAULTS = {
    "region": os.environ.get("FLTA_TEE_REGION", "eu-west-1"),
    "instance_type": os.environ.get("FLTA_TEE_INSTANCE_TYPE", "c5n.xlarge"),
    "key_name": os.environ.get("FLTA_TEE_KEYPAIR", "flta-tee-keypair"),
    "security_group": os.environ.get("FLTA_TEE_SG", "flta-tee-sg"),
    "iam_role": os.environ.get("FLTA_TEE_IAM_ROLE", "flta-tee-instance-role"),
    "project_tag": os.environ.get("FLTA_TEE_PROJECT_TAG", "flta-tee"),
    "ebs_gb": int(os.environ.get("FLTA_TEE_EBS_GB", "50")),
    "budget_gbp": float(os.environ.get("FLTA_TEE_BUDGET_GBP", "100")),
    "budget_currency": os.environ.get("FLTA_TEE_BUDGET_CCY", "GBP"),
    "operator_email": os.environ.get("FLTA_TEE_OPERATOR_EMAIL", "johnlsmith1880@gmail.com"),
    "run_id": os.environ.get("FLTA_RUN_ID", "sq6-campaign"),
    "enclave_cpus": int(os.environ.get("FLTA_TEE_ENCLAVE_CPUS", "2")),
    "enclave_mem_mib": int(os.environ.get("FLTA_TEE_ENCLAVE_MEM_MIB", "4096")),
    "vpc_cidr": os.environ.get("FLTA_TEE_VPC_CIDR", "10.0.0.0/16"),
    "subnet_cidr": os.environ.get("FLTA_TEE_SUBNET_CIDR", "10.0.1.0/24"),
    # Where the host fetches the harness to build the enclave image. Set to your
    # repo's clone URL; if empty the host installs the toolchain and leaves a
    # README so you can scp the code up.
    "repo_url": os.environ.get("FLTA_TEE_REPO_URL", ""),
}

PRICE_PER_HOUR_GBP = {"c5n.xlarge": 0.17, "c5n.2xlarge": 0.34}
EBS_GP3_GBP_PER_GB_MONTH = 0.085


@dataclass
class Cfg:
    region: str; instance_type: str; key_name: str; security_group: str
    iam_role: str; project_tag: str; ebs_gb: int; budget_gbp: float
    budget_currency: str; operator_email: str; run_id: str; enclave_cpus: int
    enclave_mem_mib: int; vpc_cidr: str; subnet_cidr: str; repo_url: str

    @staticmethod
    def load() -> "Cfg":
        return Cfg(**DEFAULTS)


def cost_estimate(cfg: Cfg, hours: float = 10.0) -> dict:
    hourly = PRICE_PER_HOUR_GBP.get(cfg.instance_type, 0.20)
    compute = hourly * hours
    ebs = EBS_GP3_GBP_PER_GB_MONTH * cfg.ebs_gb * (hours / (24 * 30))
    total = compute + ebs
    return {"instance_type": cfg.instance_type, "region": cfg.region, "hours": hours,
            "compute_gbp": round(compute, 2), "ebs_gbp": round(ebs, 2),
            "estimated_total_gbp": round(total, 2), "budget_ceiling_gbp": cfg.budget_gbp,
            "headroom_gbp": round(cfg.budget_gbp - total, 2)}


# ─── boto3 helpers ────────────────────────────────────────────────────────────

def _sess(cfg: Cfg):
    try:
        import boto3  # noqa
    except ImportError as e:
        raise SystemExit("pip install boto3 (needed for --apply)") from e
    import boto3
    return boto3.session.Session(region_name=cfg.region)


def _tag_filter(cfg: Cfg, extra: dict | None = None):
    f = [{"Name": "tag:project", "Values": [cfg.project_tag]}]
    for k, v in (extra or {}).items():
        f.append({"Name": f"tag:{k}", "Values": [v]})
    return f


def _tagspec(cfg: Cfg, resource: str, name: str):
    return [{"ResourceType": resource, "Tags": [
        {"Key": "project", "Value": cfg.project_tag},
        {"Key": "Name", "Value": name},
        {"Key": "flta-run-id", "Value": cfg.run_id}]}]


def _user_data(cfg: Cfg) -> str:
    """Cloud-init: install nitro-cli + Docker, configure the enclave allocator,
    and (if FLTA_TEE_REPO_URL is set) clone the harness and build the .eif."""
    fetch = (
        f"cd /var/lib/flta_eval && git clone {cfg.repo_url} repo && cd repo && "
        f"docker build -f flta_eval/tee/aggregate.dockerfile -t flta-tee-aggregate . && "
        f"nitro-cli build-enclave --docker-uri flta-tee-aggregate "
        f"--output-file /var/lib/flta_eval/enclave/aggregate.eif | tee /var/lib/flta_eval/enclave/pcr.json"
        if cfg.repo_url else
        "echo 'Set FLTA_TEE_REPO_URL or scp the harness to /var/lib/flta_eval/repo, then: "
        "docker build -f flta_eval/tee/aggregate.dockerfile -t flta-tee-aggregate . && "
        "nitro-cli build-enclave --docker-uri flta-tee-aggregate --output-file "
        "/var/lib/flta_eval/enclave/aggregate.eif' > /var/lib/flta_eval/README.txt"
    )
    return "\n".join([
        "#!/bin/bash", "set -xe",
        "mkdir -p /var/lib/flta_eval/enclave /var/lib/flta_eval/runs",
        "amazon-linux-extras install -y aws-nitro-enclaves-cli docker || yum install -y aws-nitro-enclaves-cli aws-nitro-enclaves-cli-devel docker",
        "yum install -y git",
        "usermod -aG ne ec2-user || true", "usermod -aG docker ec2-user || true",
        # Allocate enclave resources, then enable allocator + docker.
        f"sed -i 's/^cpu_count:.*/cpu_count: {cfg.enclave_cpus}/' /etc/nitro_enclaves/allocator.yaml || true",
        f"sed -i 's/^memory_mib:.*/memory_mib: {cfg.enclave_mem_mib}/' /etc/nitro_enclaves/allocator.yaml || true",
        "systemctl enable --now nitro-enclaves-allocator.service || true",
        "systemctl enable --now docker || true",
        fetch,
    ])


# ─── scaffold (§10.1) ─────────────────────────────────────────────────────────

def scaffold(cfg: Cfg, apply: bool) -> None:
    plan = [
        f"VPC {cfg.vpc_cidr} + IGW + public subnet {cfg.subnet_cidr} (auto-assign public IP)",
        f"security group {cfg.security_group!r} (no inbound; SSM over outbound 443)",
        f"IAM role + instance profile {cfg.iam_role!r} (AmazonSSMManagedInstanceCore)",
        f"EC2 key pair {cfg.key_name!r} → ./{cfg.key_name}.pem",
        f"AWS Budgets alarm £{cfg.budget_gbp:.0f}/month ({cfg.budget_currency}) → {cfg.operator_email}",
    ]
    print("scaffold (§10.1, ~£0) — plan:")
    for p in plan:
        print("  -", p)
    if not apply:
        print("DRY-RUN: nothing created. Re-run with --apply.")
        return

    sess = _sess(cfg)
    ec2 = sess.client("ec2"); iam = sess.client("iam")
    sts = sess.client("sts"); account = sts.get_caller_identity()["Account"]

    # VPC (idempotent by tag).
    vpcs = ec2.describe_vpcs(Filters=_tag_filter(cfg))["Vpcs"]
    if vpcs:
        vpc_id = vpcs[0]["VpcId"]; print("  reuse VPC", vpc_id)
    else:
        vpc_id = ec2.create_vpc(CidrBlock=cfg.vpc_cidr,
                                TagSpecifications=_tagspec(cfg, "vpc", "flta-tee-vpc"))["Vpc"]["VpcId"]
        ec2.get_waiter("vpc_available").wait(VpcIds=[vpc_id])
        ec2.modify_vpc_attribute(VpcId=vpc_id, EnableDnsHostnames={"Value": True})
        print("  created VPC", vpc_id)
    # IGW
    igws = ec2.describe_internet_gateways(Filters=_tag_filter(cfg))["InternetGateways"]
    if igws:
        igw_id = igws[0]["InternetGatewayId"]
    else:
        igw_id = ec2.create_internet_gateway(TagSpecifications=_tagspec(cfg, "internet-gateway", "flta-tee-igw"))["InternetGateway"]["InternetGatewayId"]
        ec2.attach_internet_gateway(InternetGatewayId=igw_id, VpcId=vpc_id)
    # Subnet
    subs = ec2.describe_subnets(Filters=_tag_filter(cfg))["Subnets"]
    if subs:
        subnet_id = subs[0]["SubnetId"]
    else:
        subnet_id = ec2.create_subnet(VpcId=vpc_id, CidrBlock=cfg.subnet_cidr,
                                      TagSpecifications=_tagspec(cfg, "subnet", "flta-tee-subnet"))["Subnet"]["SubnetId"]
        ec2.modify_subnet_attribute(SubnetId=subnet_id, MapPublicIpOnLaunch={"Value": True})
    # Route table → IGW
    rts = ec2.describe_route_tables(Filters=_tag_filter(cfg))["RouteTables"]
    if not rts:
        rt_id = ec2.create_route_table(VpcId=vpc_id, TagSpecifications=_tagspec(cfg, "route-table", "flta-tee-rt"))["RouteTable"]["RouteTableId"]
        ec2.create_route(RouteTableId=rt_id, DestinationCidrBlock="0.0.0.0/0", GatewayId=igw_id)
        ec2.associate_route_table(RouteTableId=rt_id, SubnetId=subnet_id)
    # Security group (no inbound; egress all is the SG default)
    sgs = ec2.describe_security_groups(Filters=[*_tag_filter(cfg), {"Name": "group-name", "Values": [cfg.security_group]}])["SecurityGroups"]
    if not sgs:
        ec2.create_security_group(GroupName=cfg.security_group, Description="flta-tee SSM-only",
                                  VpcId=vpc_id, TagSpecifications=_tagspec(cfg, "security-group", cfg.security_group))
    # IAM role + instance profile
    try:
        iam.get_role(RoleName=cfg.iam_role)
    except iam.exceptions.NoSuchEntityException:
        iam.create_role(RoleName=cfg.iam_role, AssumeRolePolicyDocument=json.dumps({
            "Version": "2012-10-17", "Statement": [{"Effect": "Allow",
                "Principal": {"Service": "ec2.amazonaws.com"}, "Action": "sts:AssumeRole"}]}))
        iam.attach_role_policy(RoleName=cfg.iam_role,
            PolicyArn="arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore")
    try:
        iam.get_instance_profile(InstanceProfileName=cfg.iam_role)
    except iam.exceptions.NoSuchEntityException:
        iam.create_instance_profile(InstanceProfileName=cfg.iam_role)
        iam.add_role_to_instance_profile(InstanceProfileName=cfg.iam_role, RoleName=cfg.iam_role)
    # Key pair (save .pem locally if newly created)
    if not ec2.describe_key_pairs(Filters=[{"Name": "key-name", "Values": [cfg.key_name]}])["KeyPairs"]:
        km = ec2.create_key_pair(KeyName=cfg.key_name)["KeyMaterial"]
        path = f"./{cfg.key_name}.pem"; open(path, "w").write(km); os.chmod(path, 0o600)
        print("  wrote private key", path)
    # Budget alarm
    budgets = sess.client("budgets")
    try:
        budgets.create_budget(AccountId=account, Budget={
            "BudgetName": "flta-tee-monthly", "BudgetLimit": {"Amount": str(int(cfg.budget_gbp)), "Unit": cfg.budget_currency},
            "TimeUnit": "MONTHLY", "BudgetType": "COST",
            "CostFilters": {"TagKeyValue": [f"user:project${cfg.project_tag}"]}},
            NotificationsWithSubscribers=[{
                "Notification": {"NotificationType": "ACTUAL", "ComparisonOperator": "GREATER_THAN",
                                 "Threshold": 100.0, "ThresholdType": "PERCENTAGE"},
                "Subscribers": [{"SubscriptionType": "EMAIL", "Address": cfg.operator_email}]}])
        print("  created budget alarm")
    except budgets.exceptions.DuplicateRecordException:
        print("  budget alarm already exists")
    print("scaffold complete — nothing running yet, cost ≈ £0.")


# ─── up (§10.2) ───────────────────────────────────────────────────────────────

def _find_instance(ec2, cfg: Cfg):
    r = ec2.describe_instances(Filters=[*_tag_filter(cfg, {"flta-run-id": cfg.run_id}),
                                        {"Name": "instance-state-name", "Values": ["pending", "running", "stopping", "stopped"]}])
    for res in r["Reservations"]:
        for inst in res["Instances"]:
            return inst
    return None


def up(cfg: Cfg, apply: bool, spot: bool) -> None:
    est = cost_estimate(cfg)
    print(f"up — {cfg.instance_type} Nitro host (enclave {cfg.enclave_cpus} vCPU / {cfg.enclave_mem_mib} MiB), "
          f"{cfg.ebs_gb} GB gp3, {'SPOT' if spot else 'on-demand'}, run-id {cfg.run_id}. "
          f"Est £{est['estimated_total_gbp']}/run (ceiling £{est['budget_ceiling_gbp']:.0f}).")
    if not apply:
        print("DRY-RUN: nothing launched. Re-run with --apply (after `scaffold --apply`).")
        return

    sess = _sess(cfg)
    ec2 = sess.client("ec2"); ssm = sess.client("ssm"); cw = sess.client("cloudwatch")
    existing = _find_instance(ec2, cfg)
    if existing and existing["State"]["Name"] in ("pending", "running"):
        print("  reusing running instance", existing["InstanceId"]); _print_next(cfg, existing["InstanceId"]); return

    sgs = ec2.describe_security_groups(Filters=[*_tag_filter(cfg), {"Name": "group-name", "Values": [cfg.security_group]}])["SecurityGroups"]
    subs = ec2.describe_subnets(Filters=_tag_filter(cfg))["Subnets"]
    if not sgs or not subs:
        raise SystemExit("run `scaffold --apply` first (no SG/subnet found)")
    ami = ssm.get_parameter(Name="/aws/service/ami-amazon-linux-latest/amzn2-ami-hvm-x86_64-gp2")["Parameter"]["Value"]

    kwargs = dict(
        ImageId=ami, InstanceType=cfg.instance_type, MinCount=1, MaxCount=1,
        KeyName=cfg.key_name, SecurityGroupIds=[sgs[0]["GroupId"]], SubnetId=subs[0]["SubnetId"],
        IamInstanceProfile={"Name": cfg.iam_role}, EnclaveOptions={"Enabled": True},
        BlockDeviceMappings=[{"DeviceName": "/dev/xvda",
                              "Ebs": {"VolumeSize": cfg.ebs_gb, "VolumeType": "gp3", "DeleteOnTermination": True}}],
        UserData=base64.b64encode(_user_data(cfg).encode()).decode(),
        TagSpecifications=_tagspec(cfg, "instance", f"flta-tee-{cfg.run_id}"),
    )
    if spot:
        kwargs["InstanceMarketOptions"] = {"MarketType": "spot",
            "SpotOptions": {"MaxPrice": str(PRICE_PER_HOUR_GBP.get(cfg.instance_type, 0.2)), "SpotInstanceType": "one-time"}}
    inst_id = ec2.run_instances(**kwargs)["Instances"][0]["InstanceId"]
    print("  launching", inst_id, "…"); ec2.get_waiter("instance_running").wait(InstanceIds=[inst_id])

    # 30-min idle auto-stop (CPU < 5% for 6×5min) → stop the instance.
    cw.put_metric_alarm(AlarmName=f"flta-tee-idle-{inst_id}", AlarmDescription="auto-stop idle enclave host",
        Namespace="AWS/EC2", MetricName="CPUUtilization", Statistic="Average", Period=300,
        EvaluationPeriods=6, Threshold=5.0, ComparisonOperator="LessThanThreshold",
        Dimensions=[{"Name": "InstanceId", "Value": inst_id}],
        AlarmActions=[f"arn:aws:automate:{cfg.region}:ec2:stop"])
    _print_next(cfg, inst_id)


def _print_next(cfg: Cfg, inst_id: str) -> None:
    print(f"\n  instance {inst_id} is up. Connect (no inbound SSH opened):")
    print(f"    aws ssm start-session --target {inst_id} --region {cfg.region}")
    print("  On the host: nitro-cli describe-enclaves; build the .eif (user-data did this if "
          "FLTA_TEE_REPO_URL was set), then pin its PCR0 in card/example_chain.json and run "
          "SQ-6 with tee_mode=nitro. `make tee-down APPLY=1` when finished.")


def status(cfg: Cfg) -> None:
    sess = _sess(cfg); inst = _find_instance(sess.client("ec2"), cfg)
    if not inst:
        print("no instance for run-id", cfg.run_id); return
    print(json.dumps({"instance_id": inst["InstanceId"], "state": inst["State"]["Name"],
                      "type": inst["InstanceType"], "public_ip": inst.get("PublicIpAddress"),
                      "enclave_enabled": inst.get("EnclaveOptions", {}).get("Enabled")}, indent=2))


def down(cfg: Cfg, apply: bool) -> None:
    print(f"down — terminate run-id {cfg.run_id} instance, snapshot its EBS, remove idle alarm.")
    if not apply:
        print("DRY-RUN: nothing terminated. Re-run with --apply."); return
    sess = _sess(cfg); ec2 = sess.client("ec2"); cw = sess.client("cloudwatch")
    inst = _find_instance(ec2, cfg)
    if not inst:
        print("  no instance to terminate"); return
    inst_id = inst["InstanceId"]
    for bd in inst.get("BlockDeviceMappings", []):
        vol = bd.get("Ebs", {}).get("VolumeId")
        if vol:
            ec2.create_snapshot(VolumeId=vol, Description=f"flta-tee {cfg.run_id} {inst_id}",
                                TagSpecifications=_tagspec(cfg, "snapshot", f"flta-tee-{cfg.run_id}"))
    ec2.terminate_instances(InstanceIds=[inst_id])
    try:
        cw.delete_alarms(AlarmNames=[f"flta-tee-idle-{inst_id}"])
    except Exception:
        pass
    print("  terminated", inst_id, "+ snapshot taken + alarm removed. Back to £0.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command", choices=["cost-estimate", "scaffold", "up", "status", "down"])
    ap.add_argument("--apply", action="store_true", help="actually call AWS (default: dry-run)")
    ap.add_argument("--spot", action="store_true")
    ap.add_argument("--hours", type=float, default=10.0)
    args = ap.parse_args()
    cfg = Cfg.load()
    if args.command == "cost-estimate":
        print(json.dumps(cost_estimate(cfg, hours=args.hours), indent=2))
    elif args.command == "scaffold":
        scaffold(cfg, args.apply)
    elif args.command == "up":
        up(cfg, args.apply, args.spot)
    elif args.command == "status":
        status(cfg)
    elif args.command == "down":
        down(cfg, args.apply)


if __name__ == "__main__":
    main()
