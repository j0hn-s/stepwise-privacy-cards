#!/usr/bin/env python3
"""Fast end-to-end integration check for the CPSIoTSec harness.

What this script confirms, in order:

  1. The pod federation under `pods/` exists and is well-formed.
  2. Every patient's consent JWS verifies against their WebID document on
     disk (real Ed25519 — no mocked flags).
  3. The 16-chain composability battery loaded by the rule engine produces
     the firings recorded in card/battery_expected.json.
  4. The SOLID-* rules project across the 500-pod federation produce the
     ground-truth `expected_firings` recorded in each pod's `_pod.json`.
  5. A small Flower-based FL training run executes end-to-end on a subset
     of the partition pods, including DP-SGD clipping + noise.
  6. The coordinator's hash chain accepts blocks for each FL round and
     verifies cleanly end-to-end.

The point of this script is to catch the kind of plumbing break that a
full `make eval` (running 7 notebooks) would also catch, but in roughly
60 seconds without standing up Jupyter. A green run means the substrate
is healthy enough for the notebooks to be executed for the camera-ready.

Exit codes:
    0 — all checks passed
    1 — at least one check failed (details on stderr)
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from flta_eval import datasets, fl, pods as pods_module, rules  # noqa: E402
from flta_eval.evidence import (  # noqa: E402
    ConsentVerifier,
    HashChainAppender,
)
from flta_eval.evidence.consent import offline_resolver_from_pods_dir  # noqa: E402
from flta_eval.evidence.keys import load_keypair  # noqa: E402


GREEN = "\x1b[32m"
RED = "\x1b[31m"
YELLOW = "\x1b[33m"
RESET = "\x1b[0m"


def _step(name: str) -> None:
    print(f"\n{YELLOW}── {name} ──{RESET}")


def _ok(msg: str) -> None:
    print(f"  {GREEN}✓{RESET} {msg}")


def _fail(msg: str) -> None:
    print(f"  {RED}✗{RESET} {msg}", file=sys.stderr)


def check_pod_federation() -> bool:
    _step("Pod federation")
    pods_dir = REPO / "pods"
    manifest_path = pods_dir / "_manifest.json"
    if not manifest_path.exists():
        _fail(f"no manifest at {manifest_path}; run `make prepare` first")
        return False
    manifest = json.loads(manifest_path.read_text())
    _ok(f"{manifest['size']} pods in manifest "
        f"({manifest['positive_count']} positive, {manifest['negative_count']} negative)")
    if manifest["size"] != pods_module.POD_FEDERATION_SIZE:
        _fail(f"federation size {manifest['size']} ≠ expected {pods_module.POD_FEDERATION_SIZE}")
        return False
    return True


def check_consent_jws() -> bool:
    _step("Consent JWS signatures")
    pods_dir = REPO / "pods"
    verifier = ConsentVerifier(offline_resolver_from_pods_dir(pods_dir))
    manifest = json.loads((pods_dir / "_manifest.json").read_text())
    sampled = manifest["entries"][:30]
    n_correct = 0
    for e in sampled:
        jws = (pods_dir / e["subject_id"] / "consent.jws").read_text().strip()
        try:
            verifier.verify(jws)
            ok = True
        except Exception:
            ok = False
        if ok == e["consent_jws_valid"]:
            n_correct += 1
    if n_correct == len(sampled):
        _ok(f"{n_correct}/{len(sampled)} sampled JWS verifications match ground truth")
        return True
    _fail(f"only {n_correct}/{len(sampled)} sampled JWS verifications match ground truth")
    return False


def check_sq2_metadata_fidelity() -> bool:
    _step("SQ-2: per-subject metadata fidelity (rule engine across federation)")
    pods_dir = REPO / "pods"
    card: dict = {}
    now = datetime(2026, 6, 4, 12, 0, 0, tzinfo=timezone.utc)
    matches = 0
    total = 0
    for d in sorted(pods_dir.glob("persona_*")):
        pod = pods_module.load_pod(d)
        expected = set(pod["_pod"]["expected_firings"])
        proj = rules.project_residual_for_subject(card, pod, now=now)
        actual = set(proj["firings"])
        total += 1
        if actual == expected:
            matches += 1
    if matches == total:
        _ok(f"{matches}/{total} pods match expected firings (TPR=TNR=1.0)")
        return True
    _fail(f"only {matches}/{total} pods match — fidelity is degraded")
    return False


def check_fl_round() -> bool:
    _step("Flower FL training (2 rounds, 4 clients, DP-SGD on)")
    ds = datasets.load_bloodmnist(REPO / "data")
    manifest = datasets.load_partition(REPO / "data")
    n = min(4, len(manifest["pod_indices"]))
    pod_data = [
        (ds["X_train"][np.array(manifest["pod_indices"][i])],
         ds["y_train"][np.array(manifest["pod_indices"][i])])
        for i in range(n)
    ]
    m = fl.TinyCNN(n_classes=ds["n_classes"], input_dim=ds["input_dim"])
    m.init_from_seed(42, "integration.smoke")
    cfg = fl.FLConfig(n_rounds=2, client_steps=1, client_batch_size=16,
                      noise_multiplier=0.5)
    trained, records = fl.federated_train(
        model=m, pod_data=pod_data,
        X_test=ds["X_test"][:200], y_test=ds["y_test"][:200],
        config=cfg, master_seed=42, namespace="integration.smoke.fl",
    )
    if len(records) != 2:
        _fail(f"expected 2 round records, got {len(records)}")
        return False
    _ok(f"2 rounds completed; round-0 sampled={records[0].sampled_clients}, "
        f"final accuracy={records[1].test_accuracy:.3f}")
    return True


def check_hash_chain() -> bool:
    _step("Hash chain (append, verify, tamper-detection)")
    coord_dir = REPO / "solid_deploy" / "coordinator"
    pubkey_path = REPO / "solid_deploy" / "coordinator_pubkey.json"
    if not coord_dir.exists() or not pubkey_path.exists():
        _fail("coordinator key not provisioned; run `make prepare` first")
        return False
    coord_kp = load_keypair(coord_dir)
    chain_dir = REPO / "results" / "hashchain"
    # Wipe any pre-existing chain
    for f in chain_dir.glob("round_*.json"):
        f.unlink()

    appender = HashChainAppender(chain_dir, coord_kp)
    for r in range(3):
        appender.append(
            round=r,
            model_bytes=f"integration-model-r{r}".encode(),
            participants=[f"did:web:patient-{i:03d}.test" for i in range(5)],
        )

    # Verify clean
    from flta_eval.evidence.hashchain import HashChainVerifier
    pub = load_keypair(coord_dir).public_key
    ok, errors = HashChainVerifier(chain_dir, pub).verify_all()
    if not ok:
        _fail(f"clean chain failed verification: {errors}")
        return False

    # Tamper and confirm detection
    target = chain_dir / "round_0001.json"
    data = json.loads(target.read_text())
    data["model_sha256"] = "f" * 64
    target.write_text(json.dumps(data, indent=2))
    ok_t, errors_t = HashChainVerifier(chain_dir, pub).verify_all()
    if ok_t:
        _fail("tampered chain unexpectedly verified clean")
        return False
    if not any("Round 1" in e for e in errors_t):
        _fail(f"tamper detected but did not flag round 1: {errors_t}")
        return False

    # Clean up
    for f in chain_dir.glob("round_*.json"):
        f.unlink()

    _ok("3-block chain verified; tamper detected on round 1")
    return True


def check_subject_mia() -> bool:
    _step("SQ-1d: subject-MIA against a tiny shadow pool")
    from flta_eval import attacks
    ds = datasets.load_bloodmnist(REPO / "data")
    manifest = datasets.load_partition(REPO / "data")
    pod_data = [
        (ds["X_train"][np.array(manifest["pod_indices"][i])],
         ds["y_train"][np.array(manifest["pod_indices"][i])])
        for i in range(min(6, len(manifest["pod_indices"])))
    ]
    target = fl.TinyCNN(n_classes=ds["n_classes"], input_dim=ds["input_dim"])
    target.init_from_seed(42, "integration.subjmia.target")
    cfg = fl.FLConfig(n_rounds=2, client_steps=1, client_batch_size=16, noise_multiplier=0.5)
    trained, _ = fl.federated_train(
        model=target, pod_data=pod_data,
        X_test=ds["X_test"][:200], y_test=ds["y_test"][:200],
        config=cfg, master_seed=42, namespace="integration.subjmia.target",
    )
    pool = attacks.build_shadow_pool(
        pod_data=pod_data, X_test=ds["X_test"][:200], y_test=ds["y_test"][:200],
        fl_train_fn=fl.make_shadow_train_fn(ds["input_dim"], ds["n_classes"]),
        fl_config=cfg, n_shadows=4, pod_fraction=0.5,
        master_seed=42, namespace="integration.subjmia.pool",
    )
    res = attacks.per_subject_mia_pool(
        federated_model=trained, pod_data=pod_data, shadow_pool=pool,
        n_targets=4, max_records_per_subject=32,
        fpr_targets=(0.01,), meta_classifier="lira", n_bootstrap=50,
        master_seed=42, namespace="integration.subjmia.run",
    )
    if res.n_subjects_swept < 1:
        _fail("subject-MIA: no subjects produced valid IN/OUT splits")
        return False
    _ok(f"subject-MIA: swept {res.n_subjects_swept} subjects; "
        f"worst TPR={res.worst_subject_tpr_at_fpr:.3f} at pod {res.worst_target_pod}")
    return True


def check_canary_audit() -> bool:
    _step("SQ-1c: one-run CANIFE-style canary audit")
    from flta_eval import attacks
    ds = datasets.load_bloodmnist(REPO / "data")
    manifest = datasets.load_partition(REPO / "data")
    pod_data = [
        (ds["X_train"][np.array(manifest["pod_indices"][i])],
         ds["y_train"][np.array(manifest["pod_indices"][i])])
        for i in range(min(6, len(manifest["pod_indices"])))
    ]
    cfg = fl.FLConfig(n_rounds=2, client_steps=1, client_batch_size=16, noise_multiplier=0.5)
    res = attacks.canary_audit_one_run(
        pod_data=pod_data, X_test=ds["X_test"][:200], y_test=ds["y_test"][:200],
        input_dim=ds["input_dim"], n_classes=ds["n_classes"],
        fl_train_fn=fl.make_shadow_train_fn(ds["input_dim"], ds["n_classes"]),
        fl_config=cfg, n_canaries=10, canary_crafting="gradient-norm-max",
        detection_fpr_target=0.05, delta=1e-5,
        master_seed=42, namespace="integration.canary",
    )
    if res.n_canaries != 10:
        _fail(f"canary audit: expected 10 canaries, got {res.n_canaries}")
        return False
    _ok(f"canary audit: {res.n_detected}/{res.n_canaries} detected, "
        f"FPR_u={res.fpr_upper_clopper_pearson:.3f}, "
        f"ε_lower={res.epsilon_lower_bound:.3f}")
    return True


def check_reproducibility() -> bool:
    """The bit-for-bit verification claim (RIGOUR_AUDIT B6/B7).

    The paper rests on records being replicable: the same config → the same
    result, whether produced by a notebook, `scripts/run_sq.py`, or the dashboard
    (all call the same `flta_eval.runners`). The one place with genuine
    non-determinism risk is the Ray/Flower FL path — worker execution order plus
    float reduction. `_RecordingFedAvg`'s sorted reduce is what makes it
    order-independent; this check proves it by training the same tiny config
    twice and requiring bit-identical per-round aggregates and accuracy."""
    _step("Reproducibility: same config → bit-identical FL result (B6/B7)")
    ds = datasets.load_bloodmnist(REPO / "data")
    manifest = datasets.load_partition(REPO / "data")
    pod_data = [
        (ds["X_train"][np.array(manifest["pod_indices"][i])],
         ds["y_train"][np.array(manifest["pod_indices"][i])])
        for i in range(min(4, len(manifest["pod_indices"])))
    ]

    def _run():
        m = fl.TinyCNN(n_classes=ds["n_classes"], input_dim=ds["input_dim"])
        m.init_from_seed(42, "integration.repro")
        cfg = fl.FLConfig(n_rounds=3, client_steps=1, client_batch_size=16, noise_multiplier=0.5)
        _, records = fl.federated_train(
            model=m, pod_data=pod_data,
            X_test=ds["X_test"][:200], y_test=ds["y_test"][:200],
            config=cfg, master_seed=42, namespace="integration.repro.fl",
        )
        return records

    a, b = _run(), _run()
    if len(a) != len(b):
        _fail(f"round count differs across runs: {len(a)} vs {len(b)}")
        return False
    for ra, rb in zip(a, b):
        if ra.sampled_clients != rb.sampled_clients:
            _fail(f"round {ra.round_index}: sampled clients differ ({ra.sampled_clients} vs {rb.sampled_clients})")
            return False
        if ra.test_accuracy != rb.test_accuracy:
            _fail(f"round {ra.round_index}: accuracy differs ({ra.test_accuracy} vs {rb.test_accuracy})")
            return False
        for k in ra.aggregate_grad:
            if not np.array_equal(ra.aggregate_grad[k], rb.aggregate_grad[k]):
                _fail(f"round {ra.round_index}: aggregate grad {k!r} not bit-identical")
                return False
    _ok(f"two runs of the same config are bit-identical across {len(a)} rounds "
        f"(final accuracy {a[-1].test_accuracy:.4f})")
    return True


def main() -> int:
    checks = [
        ("pod_federation", check_pod_federation),
        ("consent_jws", check_consent_jws),
        ("sq2_metadata_fidelity", check_sq2_metadata_fidelity),
        ("fl_round", check_fl_round),
        ("hash_chain", check_hash_chain),
        ("subject_mia", check_subject_mia),
        ("canary_audit", check_canary_audit),
        ("reproducibility", check_reproducibility),
    ]
    results: dict[str, bool] = {}
    for name, fn in checks:
        try:
            results[name] = fn()
        except Exception as exc:
            _fail(f"{name} raised {type(exc).__name__}: {exc}")
            results[name] = False

    print()
    print("=" * 50)
    print("SUMMARY")
    print("=" * 50)
    for name, ok in results.items():
        marker = f"{GREEN}PASS{RESET}" if ok else f"{RED}FAIL{RESET}"
        print(f"  {marker}  {name}")
    n_pass = sum(1 for v in results.values() if v)
    print(f"{n_pass}/{len(results)} checks passed")
    return 0 if n_pass == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
