"""SQ-1c — one-run canary audit (empirical ε lower bound).

Injects gradient-norm-maximising canaries (CANIFE-lite) into the federation,
runs one FL training, and counts detections to produce a Clopper-Pearson-bounded
empirical lower bound on ε [Steinke-Nasr-Jagielski NeurIPS 2023; Maddock et al.
CANIFE ICLR 2023]. A single training run, no shadow pool.
"""

from __future__ import annotations

from flta_eval import attacks, audit, fl
from flta_eval.runners.data import build_silos
from flta_eval.runners.output import RunOutput
from flta_eval.runners.registry import register
from flta_eval.runners.spec import RunSpec


@register("sq1c")
def run_sq1c_canary(spec: RunSpec) -> RunOutput:
    s = spec.scaled()
    ns = s.derived_namespace()
    _, silo_data, ds = build_silos(s)

    # `scaled()` clears paper_scale, so read the original flag for the canary count.
    n_canaries = 200 if spec.paper_scale else 50
    res = attacks.canary_audit_one_run(
        pod_data=silo_data.pod_data,
        X_test=ds["X_test"],
        y_test=ds["y_test"],
        input_dim=ds["input_dim"],
        n_classes=ds["n_classes"],
        fl_train_fn=fl.make_shadow_train_fn(ds["input_dim"], ds["n_classes"]),
        fl_config=s.base_fl_config(),
        n_canaries=n_canaries,
        canary_crafting="gradient-norm-max",
        detection_fpr_target=0.01,
        delta=1e-5,
        master_seed=s.master_seed,
        namespace=ns + ".canary",
    )

    result = {
        "headline_metric": "epsilon_lower_bound",
        "epsilon_lower_bound": res.epsilon_lower_bound,
        "n_canaries": res.n_canaries,
        "n_detected": res.n_detected,
        "n_false_positives": res.n_false_positives,
        "tpr_lower_clopper_pearson": res.tpr_lower_clopper_pearson,
        "fpr_upper_clopper_pearson": res.fpr_upper_clopper_pearson,
        "delta": res.delta,
        "canary_crafting": res.canary_crafting,
        "analytic_epsilon": s.analytic_epsilon(),
        "note": ("Empirical ε lower bound from a one-run canary audit; complements the "
                 "analytic PRV ε (upper bound) — the gap is the auditing slack."),
    }
    record_path = audit.write_result_record(
        target_dir=s.repo_root / "results" / "sq1",
        attack="canary_audit",
        variant="SQ-1c",
        threat_profile=s.threat_profile,
        dataset={"name": "bloodmnist"},
        config=s.canonical_config(),
        seed_namespace=ns,
        result=result,
    )
    return RunOutput(record_path=record_path,
                     record={"result": result, "config_hash_sha256": s.config_hash()})
