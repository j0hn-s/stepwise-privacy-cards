"""SQ-7 — device-class heterogeneity.

Holds the topology fixed and sweeps the device-class mix (hospital-server /
edge-gateway / wearable-simulator), measuring how the empirical worst-record TPR
shifts. With `apply_device_profiles=True` each silo trains under its blended
device profile + per-round device dropout (O4), and — critically — the shadow
pool mirrors that treatment so the LiRA IN/OUT distributions stay calibrated
(no parity break). Device classes anchor to Pati et al. 2022, Mo et al. MobiSys
2020, Rieke et al. npj Digital Medicine 2020.
"""

from __future__ import annotations

from dataclasses import replace

from flta_eval import audit
from flta_eval.runners.output import RunOutput
from flta_eval.runners.registry import register
from flta_eval.runners.spec import RunSpec
from flta_eval.runners.sq1_per_record import measure_per_record
from flta_eval.runners.sq5_scalar import assess_orderings

# Device-mix arms over a fixed topology.
SQ7_ARMS: dict[str, dict[str, float]] = {
    "hospital-heavy": {"hospital-server": 0.8, "edge-gateway": 0.2, "wearable-simulator": 0.0},
    "balanced": {"hospital-server": 0.5, "edge-gateway": 0.3, "wearable-simulator": 0.2},
    "wearable-heavy": {"hospital-server": 0.2, "edge-gateway": 0.3, "wearable-simulator": 0.5},
}


@register("sq7")
def run_sq7_devhet(spec: RunSpec) -> RunOutput:
    s0 = spec.scaled()

    rows: list[dict] = []
    for label, mix in SQ7_ARMS.items():
        s = replace(s0, sq=f"sq7_{label}", device_mix=mix, apply_device_profiles=True)
        m = measure_per_record(s, commit_chain=False)  # parity-correct shadows (device_kw)
        plan = s.silo_plan()
        rows.append({
            "label": label,
            "device_mix": mix,
            "silo_device_counts": plan.silo_device_counts,
            "analytic_epsilon": s.analytic_epsilon()["epsilon_worst_silo"],
            "worst_record_tpr_at_fpr": m.mia.worst_record_tpr_at_fpr,
            "worst_record_tpr_ci": [m.mia.worst_record_tpr_ci_lower, m.mia.worst_record_tpr_ci_upper],
            "median_tpr_at_fpr": m.mia.median_tpr_at_fpr,
            "final_test_accuracy": m.rel.round_records[-1].test_accuracy if m.rel.round_records else None,
        })

    # Does the device mix change worst-record risk, and is the shift statistically
    # supported (CI-disjoint), reusing the SQ-5 significance assessment?
    assessment = assess_orderings(rows)
    result = {
        "headline_metric": "worst_record_tpr_by_device_mix",
        "rows": rows,
        "ordering_by_worst_tpr": assessment["empirical_order_by_worst_tpr"],
        "ordering_robust": assessment["empirical_ordering_robust"],
        "pairwise_ci_disjoint": assessment["pairwise_ci_disjoint"],
        "fpr_target": min(s0.fpr_targets),
        "note": ("Device mix is the SQ-7 treatment (per-silo profiles + per-round dropout); "
                 "shadows mirror it for LiRA parity. A shift in worst-record TPR is only "
                 "reported as robust when the arms' CIs are disjoint (cf. SQ-5)."),
    }

    record_path = audit.write_result_record(
        target_dir=s0.repo_root / "results" / "sq7",
        attack="device_heterogeneity",
        variant=f"SQ-7__{s0.meta_classifier}",
        threat_profile=s0.threat_profile,
        dataset={"name": "bloodmnist"},
        config=s0.canonical_config(),
        seed_namespace=s0.derived_namespace(),
        result=result,
    )
    return RunOutput(record_path=record_path,
                     record={"result": result, "config_hash_sha256": s0.config_hash()})
