# AWS deployment specification — TEE ablation (SQ-6)

A specification for the AWS-side resources the TEE ablation experiment depends on. This document describes *what* must exist in AWS and *why*, and the contract the in-tree code in `flta_eval/tee/` expects to find. It is not an instruction manual; the resources can be provisioned through the AWS console, Terraform, or CDK at the operator's discretion.

## 1. Scope

The TEE ablation (study question SQ-6) measures whether wrapping the FL aggregator in an AWS Nitro Enclave changes the attack outcomes a reviewer can observe on the released model. The ablation runs two arms: a *without-TEE* baseline in which the aggregator is an ordinary EC2 process, and a *with-TEE* arm in which aggregation is performed inside a Nitro Enclave attested per round.

Outside the scope of this specification: hardware TEEs (Intel SGX, ARM TrustZone), confidential VMs other than Nitro, on-prem deployments. The cloud-vs-hardware distinction is acknowledged in `docs/TEE_ABLATION.md` and in paper §VI.

## 2. Required AWS resources

| Resource | Purpose | Specification |
|---|---|---|
| **EC2 instance** (Nitro-enabled) | Hosts the FL aggregator and the enclave | Instance type `c5n.xlarge` or `c5n.2xlarge`. Nitro Enclave support enabled at launch. Minimum 4 GB of enclave-allocated memory. Linux AMI ≥ Amazon Linux 2 with `nitro-cli` installed. |
| **EBS volume** | Persistent storage for result records and attestation receipts | gp3, ≥ 50 GB. Mounted at `/var/lib/flta_eval`. |
| **IAM role** for the EC2 instance | Allows the instance to call the Nitro Enclaves attestation service | Permissions: `kms:Decrypt` against a KMS key reserved for enclave-attested decryption (if used); no additional AWS API access required. |
| **VPC + Security Group** | Network isolation | Outbound 443 to AWS service endpoints; inbound 22 from operator-controlled IPs only. No inbound traffic from public CIDRs. |
| **S3 bucket** *(optional)* | Long-term archival of attestation receipts and result records | Versioning on; bucket policy denies deletion of objects under `/attest/`. |
| **CloudWatch log group** *(optional)* | Operational visibility | Retention 7 days during evaluation; can be deleted between runs. |

No KMS-encrypted secrets are required at evaluation time. The enclave is run in development mode for SQ-6 — attestation documents are produced and verified, but no secret-managed decryption is performed. This is the right scope for a workshop-grade reproducibility artefact; production deployments would extend this with KMS-attested key release.

## 3. The contract the in-tree code expects

`flta_eval/tee/` exposes the following interface:

```python
# flta_eval/tee/runner.py
def aggregate_inside_enclave(
    client_updates: list[ClientUpdate],
    config: AggregateConfig,
) -> tuple[AggregatedModel, AttestationReceipt]: ...
```

The runner expects:

- **Nitro CLI available** in the host's `PATH` (`nitro-cli describe-enclaves`).
- **An enclave image** (`.eif`) built from `flta_eval/tee/aggregate.dockerfile` and present at `${ENCLAVE_IMAGE_PATH}` (default `/var/lib/flta_eval/enclave/aggregate.eif`).
- **An AWS region** in `${AWS_REGION}` (default `eu-west-1` for EU-resident data subjects).
- **A run identifier** in `${FLTA_RUN_ID}` so result records and attestation receipts are co-located on disk under `/var/lib/flta_eval/runs/${FLTA_RUN_ID}/`.

The runner produces, per round:

- An `AggregatedModel` (numpy-serialisable model weights).
- An `AttestationReceipt` JSON object containing: `pcr0`, `pcr1`, `pcr2` measurements; the AWS-signed certificate chain; an ISO-8601 timestamp; the SHA-256 hash of the model weights; the round index. Written to `/var/lib/flta_eval/runs/${FLTA_RUN_ID}/attest/round_${N}.json`.

The harness in `flta_eval/tee/verify_attestation.py` validates each receipt against the AWS public certificate chain before the round is committed to the SQ-6 result record. A receipt that fails verification is treated as a hard error.

## 4. The without-TEE arm

When `--no-tee` is passed to `flta_eval/tee/runner.py`, aggregation occurs in the ordinary Python process on the host. No attestation document is produced. The result records carry `tee_present: false`. This is the baseline against which the with-TEE arm is compared.

## 5. Cost-control specification

The TEE ablation must be runnable at low cost. The harness commits to the following:

| Mechanism | Behaviour |
|---|---|
| **Default off** | The harness assumes the Nitro-enabled EC2 instance is *not running* between evaluation runs. `make tee-up` provisions it; `make tee-down` terminates it. The default state of the deployment is "no instance running, zero cost". |
| **Idempotent re-provision** | `make tee-up` is safe to call repeatedly; if an instance already exists for the current `FLTA_RUN_ID` it is reused rather than duplicated. |
| **Estimated-cost dry-run** | `make tee-cost-estimate` prints the expected cost of the next experiment (based on instance hours × instance type × region), without provisioning anything. |
| **Auto-shutdown** | The harness installs a CloudWatch alarm on the instance: if no `aggregate_inside_enclave` call has been made in the previous 30 minutes, the instance is stopped. The alarm is removed by `make tee-down`. |
| **Spot-instance option** | `make tee-up TEE_SPOT=1` provisions a Spot-instance variant of the instance type with a maximum price set to the on-demand price; interruption fails the experiment cleanly rather than corrupting it. |
| **Budget alarm** | The deployment installs a CloudWatch billing alarm at £100 cumulative monthly spend on the project tag. Crossing the alarm threshold stops the instance and notifies the operator email. The £100 figure is the agreed ceiling for the CPSIoTSec 2026 experiments. |

The budget alarm is the hard upper bound. The instance type / hours expected per experiment run (estimated below) sit well inside it.

## 6. Estimated costs (informational)

Order-of-magnitude estimates for the experiment, not commitments. Actual spend will be measured and reported in `results/sq6/cost_record.json` after each run.

| Cost driver | Quantity | Unit price (eu-west-1, on-demand) | Estimated total |
|---|---|---|---|
| EC2 c5n.xlarge with enclave support | ~10 h per full run | ~£0.17/h | ~£1.70 per run |
| EBS gp3 50 GB | 50 GB-months at fraction | ~£0.085/GB-month | ~£0.50 per month |
| Data transfer (model weights only, intra-region) | < 1 GB | free intra-region | £0 |
| S3 archival of attestation receipts (optional) | < 100 MB total | ~£0.02/GB-month | < £0.01 per month |

Headroom for re-runs, debugging, and the device-heterogeneity simulation (SQ-7, which does not require Nitro) is comfortably inside the £100 ceiling.

## 7. Region selection

`eu-west-1` (Ireland) is the default for EU-resident data subjects. The deployment_context.data_subjects_jurisdiction field on the card is `["EU"]`; the AWS region must therefore be an EU region. If a future experiment requires a different region, this must be reflected on the card and may trigger COMP-JURIS-001 in the rule engine.

## 8. Audit-trail integration

Every SQ-6 result record carries the audit-trail five-tuple defined by `flta_eval/audit.py`: `harness_commit`, `dataset.sha256`, `config.config_hash_sha256`, `seed_namespace`, `timestamp_utc`. The TEE attestation receipt is additionally listed under `assurance_targets.required_artefacts[]` on the card with `evidence_class: "signed-record"` and `produced_by: "aws:nitro:enclave-attestation"`.

A reviewer reproducing the experiment must be able to: (i) re-launch the instance with `make tee-up`; (ii) re-build the enclave image deterministically from `flta_eval/tee/aggregate.dockerfile`; (iii) compare PCR0 against the value pinned in `card/example_chain.json` (the schema field `pet_components[...].parameters.attestation_pcr0_pinned`); (iv) confirm the attestation chain validates against the AWS public root.

## 9. Settled operator parameters

The following parameters have been agreed for the CPSIoTSec 2026 experimental campaign. Other operators reusing this spec should override as appropriate:

| Parameter | Value | Notes |
|---|---|---|
| Region | `eu-west-1` (Ireland) | EU-resident data subjects on the card. |
| VPC | Greenfield, project-scoped | No existing AWS infrastructure to attach to. |
| Operator email (budget alarm) | `johnlsmith1880@gmail.com` | Confirmed account holder. |
| S3 archival of attestation receipts | Off | On is appropriate for production use only. |
| EBS snapshot rotation | Once at end of evaluation campaign | Restored as needed. |
| Budget ceiling (CloudWatch alarm) | £100 cumulative per month, project tag | Hard upper bound; instance stops automatically on threshold. |

## 10. Operator setup checklist

To bring the TEE ablation environment up the first time, an operator with console access to the AWS account performs the following. All names match the values used by the harness; rename only if you intend to maintain a parallel deployment.

### 10.1 One-time setup in the AWS console (or via Terraform/CDK at operator preference)

1. **Create a VPC** in `eu-west-1`. Suggested CIDR `10.0.0.0/16`. One public subnet (`10.0.1.0/24`) and one private subnet (`10.0.2.0/24`). Internet gateway attached to the public subnet only.
2. **Create a security group** named `flta-tee-sg` in the VPC: inbound TCP 22 from your operator IP range only; outbound 443 to `0.0.0.0/0` for AWS service endpoints. No public inbound.
3. **Create an IAM role** named `flta-tee-instance-role` with the trust policy `ec2.amazonaws.com` and the managed policy `AmazonSSMManagedInstanceCore` (for operator console access without opening SSH inbound) plus a small custom policy granting `kms:Decrypt` on the deployment's KMS key (reserved for future use; not required by SQ-6).
4. **Create a KMS key** named `flta-tee-key` in `eu-west-1`. Reserve for future enclave-attested decryption; not required for SQ-6.
5. **Create a CloudWatch billing alarm** at £100 monthly on the project tag `flta-tee`. Notification to the operator email above.
6. **Generate an EC2 key pair** named `flta-tee-keypair` and download the private key to your local machine.

The above creates the cost-bounded scaffold. Nothing is running yet; AWS cost at this point is £0.

### 10.2 Per-experiment provisioning (orchestrated by `make tee-up`)

Once the harness's `flta_eval/tee/` engineering work lands (next-turn work), `make tee-up` will:

1. Launch a `c5n.xlarge` EC2 instance in the private subnet with Nitro Enclave support enabled, IAM role `flta-tee-instance-role`, security group `flta-tee-sg`, key pair `flta-tee-keypair`, EBS volume gp3 50 GB mounted at `/var/lib/flta_eval`.
2. Install `nitro-cli` and the project's enclave image (built from `flta_eval/tee/aggregate.dockerfile`) onto the instance.
3. Install the CloudWatch alarm that auto-stops the instance after 30 minutes of idle.
4. Print the instance ID and the cost-to-date estimate.

To bring the instance down: `make tee-down`. Instance terminated; EBS snapshot taken; alarms removed.

### 10.3 What operator action is needed *now*, before the harness engineering begins

The one-time setup (§10.1) can be done in advance and tested for completeness. The per-experiment provisioning (§10.2) depends on the harness code that lands in the next engineering turn. To validate the setup early, an operator can:

1. Complete §10.1 steps 1–6 in the AWS console.
2. Manually launch a `c5n.xlarge` instance in the security group + subnet, confirm SSH (or SSM Session Manager) access works.
3. Confirm the CloudWatch budget alarm fires when the instance is left running for a test interval long enough to trigger it (or set the alarm temporarily to a small value to test).
4. Terminate the test instance. Cost-to-date should be under £1.

The harness will then assume that scaffold exists and orchestrate the per-experiment provisioning automatically.

## 11. Items still pending

- The actual Nitro Enclave image build in `flta_eval/tee/aggregate.dockerfile` — engineering pending.
- The attestation verification routine in `flta_eval/tee/verify_attestation.py` — engineering pending.
- The `make tee-up` / `make tee-down` / `make tee-cost-estimate` targets — engineering pending.
- KMS-attested decryption is reserved for future use and is not required for SQ-6 in the submission state.

This document will be updated when these items land.

## 10. References

- AWS Nitro Enclaves user guide — for the Nitro CLI and enclave image format conventions (no API stability claims at the workshop level; URLs subject to AWS doc changes).
- **Trail of Bits, "A few notes on AWS Nitro Enclaves" (2024)** — practical walkthrough of attestation document structure and PCR semantics; cited in §VI of the paper for what Nitro attestation actually establishes.
- **Casella, "A performance analysis of VM-based Trusted Execution Environments for Confidential Federated Learning," arXiv:2501.11558 (2025) §4** — overhead range for VM-TEE FL.
- **Li, Hei Li et al., "tee.fail" (2024) §3** — DDR5 row-buffer side-channel; cited to acknowledge what the cloud-TEE substrate does *not* defend against.

*Last updated: 2026-06-03. Update when AWS resources change, when the enclave image dockerfile changes, or when cost data is refreshed.*
