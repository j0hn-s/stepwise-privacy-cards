"""SQ-6 — TEE ablation.

Compares aggregation **inside** a trusted enclave (secure aggregation: the
coordinator sees only the attested aggregate) against the no-TEE baseline (the
honest-but-curious coordinator sees every silo's update). The TEE arm produces
one attestation receipt per round (`flta_eval.tee`), verified end-to-end; the
privacy contrast is structural — with the enclave, per-silo updates are never
exposed, so the gradient-inversion / per-client-MIA surface (SQ-1b) is removed.

Default `tee_mode="sim"` runs fully offline and is honestly labelled as NOT a
hardware attestation; `mock` exercises signature verification; `nitro` slots in
when the operator's enclave is live (AWS_DEPLOYMENT.md). A cost record is written
each run (sim/mock → £0).
"""

from __future__ import annotations

import json
import os
from dataclasses import replace

from flta_eval import audit
from flta_eval.evidence import keys
from flta_eval.runners.chain import _serialise_aggregate
from flta_eval.runners.output import RunOutput
from flta_eval.runners.registry import register
from flta_eval.runners.spec import RunSpec
from flta_eval.runners.train import train_release
from flta_eval.tee import attest_aggregate, verify_receipt
from flta_eval.tee.attestation import SIM_PCR0


@register("sq6")
def run_sq6_tee(spec: RunSpec) -> RunOutput:
    s = spec.scaled()
    mode = s.tee_mode

    # ── TEE arm: secure aggregation + per-round attestation ──────────────────
    # In `nitro` the enclave is the aggregator, so we capture per-silo deltas to
    # ship to it (the coordinator never releases them — that is the secure
    # property); in sim/mock we attest the host-computed aggregate.
    on_spec = replace(s, sq="sq6_tee_on", secure_aggregation=(mode != "nitro"))
    rel_on = train_release(on_spec)

    attest_dir = s.repo_root / "results" / "sq6" / s.config_hash()[:16] / "attest"
    attest_dir.mkdir(parents=True, exist_ok=True)
    for stale in attest_dir.glob("round_*.json"):
        stale.unlink()

    enclave_kp = keys.generate_keypair("https://enclave.flta.example.org/webid#mock") if mode == "mock" else None
    if enclave_kp is not None:
        (attest_dir / "enclave_pubkey.json").write_text(
            json.dumps({"publicKeyJwk": enclave_kp.public_jwk()}, indent=2)
        )

    receipts = []
    verify_failures: list[str] = []
    n_attested = 0
    pub = enclave_kp.public_key if enclave_kp else None

    if mode == "nitro":
        # Host-only path: ship each round's per-silo deltas to the live enclave,
        # which aggregates + returns an AWS-signed attestation document; verify it
        # against the pinned PCR0 + AWS root before committing. Requires a Nitro
        # host (FLTA_ENCLAVE_CID, FLTA_NITRO_ROOT_CERT, pinned PCR0). See TEE_RUNBOOK §7.
        import base64
        from flta_eval.tee import nitro
        from flta_eval.tee.verify_attestation import verify_nitro_document

        enclave_cid = int(os.environ["FLTA_ENCLAVE_CID"])
        pinned_pcr0 = os.environ.get("FLTA_TEE_PINNED_PCR0")
        # Sample-weighted FedAvg: weight each silo by its pooled record count.
        # `per_client_grads` is positionally aligned with `sampled_clients`, so we
        # weight by the silo each sampled client maps to (matching _RecordingFedAvg).
        silo_sizes = [max(1, len(X)) for X, _ in rel_on.silo_data.pod_data]
        for r in rel_on.round_records:
            if not r.per_client_grads:
                continue
            weights = [silo_sizes[c] for c in r.sampled_clients]
            agg, doc = nitro.aggregate_via_enclave(
                per_silo_deltas=r.per_client_grads, weights=weights, enclave_cid=enclave_cid)
            ok, reason, parsed = verify_nitro_document(
                doc, expected_pcr0=pinned_pcr0,
                expected_user_data_hex=nitro._aggregate_sha256(agg))
            (attest_dir / f"round_{r.round_index:04d}.json").write_text(json.dumps(
                {"mode": "nitro", "round": r.round_index, "pcr0": parsed.get("pcr0"),
                 "aggregate_sha256": parsed.get("user_data"), "verified": ok,
                 "attestation_b64": base64.b64encode(doc).decode()}, indent=2))
            n_attested += 1
            if not ok:
                verify_failures.append(f"round {r.round_index}: {reason}")
        pcr0_value = pinned_pcr0
    else:
        for r in rel_on.round_records:
            rc = attest_aggregate(
                aggregate_bytes=_serialise_aggregate(r.aggregate_grad),
                round=r.round_index,
                n_clients=len(r.sampled_clients),
                timestamp_utc=audit.now_utc(),
                mode=mode,
                enclave_keypair=enclave_kp,
            )
            (attest_dir / f"round_{r.round_index:04d}.json").write_text(json.dumps(rc.to_dict(), indent=2))
            ok, reason = verify_receipt(rc, expected_pcr0=rc.pcr0, enclave_pubkey=pub)
            if not ok:
                verify_failures.append(f"round {r.round_index}: {reason}")
            receipts.append(rc)
            n_attested += 1
        pcr0_value = receipts[0].pcr0 if receipts else None
    if verify_failures:
        raise RuntimeError(f"SQ-6 attestation verification failed: {verify_failures}")

    # ── No-TEE baseline: coordinator sees per-silo updates ───────────────────
    off_spec = replace(s, sq="sq6_tee_off", secure_aggregation=False)
    rel_off = train_release(off_spec)

    tee_on_exposes = any(rr.per_client_grads for rr in rel_on.round_records)
    tee_off_exposes = any(rr.per_client_grads for rr in rel_off.round_records)

    # Cost: sim/mock touch no AWS; nitro would record EC2 spend here.
    cost_gbp = 0.0 if mode in ("sim", "mock") else None
    (s.repo_root / "results" / "sq6" / s.config_hash()[:16] / "cost_record.json").write_text(
        json.dumps({"tee_mode": mode, "estimated_gbp": cost_gbp,
                    "note": "sim/mock provision no AWS resources"}, indent=2)
    )

    is_real = mode == "nitro"
    result = {
        "headline_metric": "tee_hides_per_silo_updates",
        "tee_mode": mode,
        "hardware_rooted_attestation": is_real,
        "n_rounds_attested": n_attested,
        "attestation_verified": True,
        "pcr0": pcr0_value,
        "tee_on_exposes_per_silo_updates": bool(tee_on_exposes),     # expect False
        "tee_off_exposes_per_silo_updates": bool(tee_off_exposes),   # expect True
        "gradient_inversion_surface_removed_under_tee": (not tee_on_exposes) and tee_off_exposes,
        "final_test_accuracy_tee_on": rel_on.round_records[-1].test_accuracy if rel_on.round_records else None,
        "final_test_accuracy_no_tee": rel_off.round_records[-1].test_accuracy if rel_off.round_records else None,
        "cost_gbp": cost_gbp,
        "evidence": {
            "attestation": {
                "location": str(attest_dir.relative_to(s.repo_root)),
                # sim/mock are NOT hardware attestations — labelled honestly.
                "evidence_class": "signed-record" if mode in ("mock", "nitro") else "reproducible-record",
                "hardware_rooted": is_real,
                "note": ("real Nitro hardware-rooted attestation" if is_real
                         else f"{mode} attestation — exercises the verify path; NOT a hardware root of trust"),
            },
        },
        "caveats": [
            "sim/mock attestation is a reproducibility/plumbing aid, not a hardware root of "
            "trust; only tee_mode=nitro is a genuine enclave attestation (paper C5).",
            "Privacy benefit is structural: secure aggregation hides per-silo updates, "
            "removing the gradient-inversion surface (SQ-1b) — not measured via MIA here.",
        ],
    }

    record_path = audit.write_result_record(
        target_dir=s.repo_root / "results" / "sq6",
        attack="tee_ablation",
        variant=f"SQ-6__{mode}",
        threat_profile=s.threat_profile,
        dataset={"name": "bloodmnist"},
        config={**s.canonical_config(), "tee_mode": mode},
        seed_namespace=s.derived_namespace(),
        result=result,
    )
    return RunOutput(
        record_path=record_path,
        record={"result": result, "config_hash_sha256": s.config_hash()},
        artefacts={"n_receipts": n_attested, "attest_dir": str(attest_dir)},
    )
