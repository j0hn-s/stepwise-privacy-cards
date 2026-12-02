# SQ-6 Nitro enclave — practical runbook

A plain, minimal-effort guide to running (or deciding not to run) the trusted-
execution ablation. Read §0 and §1 first — you may not need real AWS at all.

## 0. The mental model (read this)

- A **Nitro Enclave is an isolated mini-VM carved out of a normal EC2 instance.**
  It has no network, no persistent storage, and no operator shell — only a local
  channel (vsock) to its parent EC2 host. You **cannot** run a real enclave on
  your Mac or in plain Docker; it needs a real Nitro-capable EC2 instance.
- What the enclave gives you that nothing else does: a **hardware-rooted
  attestation document** — measurements of exactly what code is running (PCR0/1/2),
  signed by AWS. That's the whole point of SQ-6: the FL aggregation boundary can
  be *attested*, not just asserted.
- The flow, end to end: launch an EC2 host → build the enclave image (`.eif`) from
  our Dockerfile (this also prints **PCR0**, the image's fingerprint) → run the
  enclave → it produces an attestation document → we verify it and **pin PCR0** in
  the card → run SQ-6 with `tee_mode="nitro"`.

## 1. Do you even need real AWS? (probably test locally first)

**The whole SQ-6 logic runs locally with no AWS, no Docker:**

```bash
make tee-mock        # SQ-6 with a mock enclave: aggregate → attest → verify → record
```

This exercises the *same* code path as the real thing, with a mock attestation
instead of a hardware one. Use it to develop and to sanity-check the SQ-6 result
shape. **Real AWS only adds one thing:** a genuine, AWS-signed PCR0 + attestation
document. The paper's contribution (the reporting discipline) does **not** hinge
on real Nitro — the paper already scopes cloud-TEE honestly (C5). So: do
everything with `make tee-mock`, and spin up AWS only when you want the real
PCR0/attestation as evidence for SQ-6. That is the minimal-effort answer.

## 2. One-time prerequisites (the bit people get stuck on)

You need three things on your Mac:

1. **AWS CLI + credentials.** Install the CLI, then:
   ```bash
   aws configure        # paste an Access Key ID + Secret, set region eu-west-1
   aws sts get-caller-identity   # must print your account — if this fails, fix it before anything else
   ```
2. **Permissions.** The IAM user/role you configured needs to create EC2, VPC,
   IAM, and Budgets resources. If you're the account root or have `AdministratorAccess`,
   you're fine. If you get `AccessDenied`, that's a permissions problem, not a bug
   in our script.
3. **The SSM Session Manager plugin** (to connect to the host without SSH):
   `brew install --cask session-manager-plugin` (or AWS's installer).

`pip install boto3` is already done. **Everything our scripts do is dry-run until
you add `APPLY=1`,** so you can preview safely.

## 3. The minimal path to a real enclave (copy-paste)

```bash
# 0) preview cost — touches nothing
make tee-cost-estimate                      # ~£1.76/run, ceiling £100

# 1) one-time scaffold (VPC, subnet, security group, IAM role, key pair, budget alarm) — ~£0
make tee-scaffold APPLY=1

# 2) tell the host where to fetch the harness so it can build the enclave image
export FLTA_TEE_REPO_URL=<your repo's git clone URL>

# 3) launch the Nitro host (c5n.xlarge, enclave enabled). ~£0.17/h, idle auto-stops in 30 min
make tee-up APPLY=1
make tee-status                             # shows instance id + state

# 4) connect (no SSH opened — SSM only)
aws ssm start-session --target <instance-id> --region eu-west-1

# 5) ON THE HOST: build the enclave image and read its PCR0 (the milestone)
cd /var/lib/flta_eval/repo                  # user-data cloned it here if FLTA_TEE_REPO_URL was set
docker build -f flta_eval/tee/aggregate.dockerfile -t flta-tee-aggregate .
nitro-cli build-enclave --docker-uri flta-tee-aggregate \
    --output-file aggregate.eif             # <-- prints PCR0/PCR1/PCR2. Copy PCR0.

# 6) pin PCR0 in the card (so tee_mode=nitro verifies against it), then:
#    nitro-cli run-enclave --eif-path aggregate.eif --cpu-count 2 --memory 4096 --debug-mode
#    nitro-cli describe-enclaves            # confirms it's running

# 7) tear down — back to £0
make tee-down APPLY=1
```

**Milestone for "it works":** step 5 prints a PCR0 and `nitro-cli describe-enclaves`
(step 6) shows a running enclave. That proves the enclave is real, measured, and
reproducible — which is the SQ-6 evidence we pin and verify.

## 4. What's automated vs what you do vs what's still hard (honest)

| Part | Status |
|---|---|
| All AWS infra (VPC/SG/IAM/key/budget, launch, idle-stop, terminate) | **Automated** (`flta_eval/tee/aws.py`, `make tee-*`). |
| Installing `nitro-cli` + Docker + building the `.eif` on the host | **Automated by user-data** if `FLTA_TEE_REPO_URL` is set; otherwise the two commands in step 5. |
| Getting PCR0 + pinning it in the card | **You** (one copy-paste from step 5; one-line card edit). |
| The full **signed attestation document** loop | **Built** (`flta_eval/tee/nitro.py` enclave server + host bridge; `verify_attestation.verify_nitro_document` for the real CBOR/COSE doc). Validated on the Nitro host — see §7 below. (It cannot run off-Nitro: vsock + the NSM exist only on a Nitro host.) |

## 5. Cost and safety

`make tee-down APPLY=1` returns you to £0. While up, a 30-minute idle CloudWatch
alarm auto-stops the instance, and a monthly **£100 budget alarm** (to your
operator email) is the hard ceiling. A full run is well under £2.

## 6. Troubleshooting

- `aws sts get-caller-identity` fails → credentials not set; redo `aws configure`.
- `AccessDenied` on `tee-scaffold`/`tee-up` → your IAM user lacks EC2/VPC/IAM/Budgets
  permissions; use an admin user or attach the policies.
- `SessionManagerPlugin is not found` → install the plugin (§2.3).
- enclave won't start / no `/dev/nitro_enclaves` → the allocator service didn't
  start; on the host: `sudo systemctl restart nitro-enclaves-allocator`.
- Wrong region / EU only → the card declares EU data subjects, so `eu-west-1` is
  required (a different region would fire COMP-JURIS-001).

## 7. Full attestation server — deployment (real per-round attestation)

This is the path for the paper's SQ-6 claim. All steps run **on the Nitro host**
(after `make tee-up APPLY=1` and `aws ssm start-session`).

1. **Get the AWS Nitro root certificate** (published by AWS) onto the host and the
   verifier machine, then `export FLTA_NITRO_ROOT_CERT=/path/to/aws_nitro_root.pem`.
   We never bundle a root of trust; verification fails closed without it.
2. **Build the enclave image with the server.** The image entrypoint is now the
   real server (`flta_eval/tee/nitro.py`), and it needs `libnsm.so` (the Nitro
   Security Module library). On an Amazon Linux host:
   ```bash
   sudo amazon-linux-extras install -y aws-nitro-enclaves-cli
   sudo yum install -y aws-nitro-enclaves-cli-devel    # provides libnsm
   # copy libnsm.so into the build context so the image can load it, then:
   docker build -f flta_eval/tee/aggregate.dockerfile -t flta-tee-aggregate .
   nitro-cli build-enclave --docker-uri flta-tee-aggregate --output-file aggregate.eif
   #  ^ copy the printed PCR0 into card/example_chain.json (attestation_pcr0_pinned)
   ```
3. **Run the enclave** and note its CID:
   ```bash
   nitro-cli run-enclave --eif-path aggregate.eif --cpu-count 2 --memory 4096 --enclave-cid 16
   nitro-cli describe-enclaves           # confirm it's running, note EnclaveCID
   ```
4. **Run SQ-6 against it.** The host bridge (`flta_eval/tee/nitro.aggregate_via_enclave`)
   ships each round's silo deltas to the enclave over vsock and gets back the
   aggregate + a real attestation document; `verify_nitro_document` checks the AWS
   chain, the COSE signature, the pinned PCR0, and that `user_data` equals the
   aggregate hash, before the round is committed:
   ```bash
   FLTA_ENCLAVE_CID=16 python scripts/run_sq.py sq6 --tee-mode nitro --tee-enabled --paper-scale
   ```
5. **Dashboard against the live enclave:** set `tee_mode=nitro` + `FLTA_ENCLAVE_CID`
   in the backend environment, then `make dashboard-backend` / `dashboard-frontend`
   as usual; the SQ-6 panel now shows real PCR0 + a verified attestation per round.
6. `make tee-down APPLY=1` when finished.

**What you must do vs what's automated:** steps 1 (root cert) and copying PCR0
into the card are manual one-liners; the build/run/verify are scripted. The
genuinely host-only parts (vsock, NSM) are exercised here for the first time —
if `nsm_get_attestation_doc` or the vsock connect fails, it's an
enclave/allocator/CID issue (see §6), not the harness logic.

*Last updated: 2026-06-04.*
