"""SQ-8 — compromised-edge attack (malicious-client profile).

A compromised silo (trust/CSS instance) injects crafted probe updates and tries
to detect whether *other* silos participated, by comparing the released model's
behaviour on a target silo's data with and without that silo in the federation
[Boenisch et al. USENIX Security 2023; Bagdasaryan et al. AISTATS 2020]. This is
the secondary calibration profile: the card's primary calibration stays
honest-but-curious (SPEC_GAPS G-THREAT-1); this run carries
`threat_profile="malicious-client"`.

Granularity note (consistent with the silo=client topology): the participation
unit is the **silo/site**, not the individual patient — a compromised trust
inferring another trust's participation. Reuses the same `fl_train_fn` as the
shadow pool, run twice (with/without the targets).
"""

from __future__ import annotations

from flta_eval import attacks, audit, fl
from flta_eval.runners.data import build_silos
from flta_eval.runners.output import RunOutput
from flta_eval.runners.registry import register
from flta_eval.runners.spec import RunSpec


@register("sq8")
def run_sq8_edge(spec: RunSpec) -> RunOutput:
    s = spec.scaled()
    ns = s.derived_namespace()

    plan, silo_data, ds = build_silos(s)
    if plan.n_silos < 2:
        raise ValueError("SQ-8 needs >=2 silos (one compromised, >=1 target)")

    # Smallest silo is the compromised edge (a small district trust); the rest
    # are the targets whose participation it probes.
    compromised = [plan.n_silos - 1]
    targets = [i for i in range(plan.n_silos) if i not in compromised]

    res = attacks.compromised_edge_attack(
        pod_data=silo_data.pod_data,
        X_test=ds["X_test"],
        y_test=ds["y_test"],
        input_dim=ds["input_dim"],
        n_classes=ds["n_classes"],
        fl_train_fn=fl.make_shadow_train_fn(ds["input_dim"], ds["n_classes"]),
        fl_config=s.base_fl_config(),
        target_pod_ids=targets,
        compromised_pod_ids=compromised,
        probe_magnitude=0.5,
        master_seed=s.master_seed,
        namespace=ns + ".compromised_edge",
    )

    result = {
        "headline_metric": "worst_silo_participation_signal_diff",
        "participation_unit": "silo",
        "worst_signal_diff": res.worst_signal_diff,
        "median_signal_diff": res.median_signal_diff,
        "worst_target_silo": res.worst_target_pod,
        "n_target_silos": res.n_target_subjects,
        "n_compromised_silos": res.n_compromised_pods,
        "probe_magnitude": res.probe_magnitude,
        "analytic_epsilon": s.analytic_epsilon(),
        "note": (
            "Secondary calibration under the malicious-client profile (the card's primary "
            "calibration stays honest-but-curious; SPEC_GAPS G-THREAT-1). Participation "
            "granularity is the silo/site, not the patient (silo=client topology)."
        ),
    }

    record_path = audit.write_result_record(
        target_dir=s.repo_root / "results" / "sq8",
        attack="compromised_edge",
        variant="SQ-8__malicious-client",
        threat_profile="malicious-client",
        dataset={"name": "bloodmnist"},
        config=s.canonical_config(),
        seed_namespace=ns,
        result=result,
    )
    return RunOutput(
        record_path=record_path,
        record={"result": result, "config_hash_sha256": s.config_hash()},
        artefacts={"per_target": res.per_target},
    )
