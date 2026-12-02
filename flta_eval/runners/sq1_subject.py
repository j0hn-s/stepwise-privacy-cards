"""SQ-1d — subject-level membership inference.

Subject-MIA [Suri et al., PoPETs 2023]: "was *this patient's* data in training?"
The subject is the patient; the signal is the mean released-model confidence on
the patient's records. Under the cross-silo topology the shadow training unit is
the silo, so a patient's IN/OUT split is by its silo's membership — passed via
`subject_units` (patient → silo) so the subject stays the patient while the
membership granularity is honestly silo-level (CRITIQUE B1; CROSS_SILO_TOPOLOGY).

Per `docs/specifications/SUBJECT_MIA_DESIGN.md`, subject-MIA is a *required
artefact* recorded in `results/sq1_subject/` — it is NOT the card's
`risk_calibration.measured_advantage` (that stays per-record, one calibration
target per card). Reuses the SQ-1a release + shadow pool.
"""

from __future__ import annotations

import numpy as np

from flta_eval import attacks, audit, datasets
from flta_eval.runners.output import RunOutput
from flta_eval.runners.registry import register
from flta_eval.runners.spec import RunSpec
from flta_eval.runners.sq1_per_record import measure_per_record


@register("sq1d")
def run_sq1d_subject(spec: RunSpec) -> RunOutput:
    s = spec.scaled()
    ns = s.derived_namespace()

    # Released silo model + silo-indexed shadow pool (no per-record pass).
    m = measure_per_record(s, do_mia=False)
    rel, pool = m.rel, m.pool

    # Per-patient subjects + patient → silo membership map.
    manifest = datasets.load_partition(s.repo_root / "data")
    pod_indices = manifest["pod_indices"]
    X, y = rel.ds["X_train"], rel.ds["y_train"]
    per_patient = [
        (X[np.asarray(pod_indices[p], dtype=np.int64)], y[np.asarray(pod_indices[p], dtype=np.int64)])
        for p in range(s.n_partition_pods)
    ]
    patient_to_silo = [0] * s.n_partition_pods
    for sid, members in enumerate(rel.plan.silo_members):
        for p in members:
            patient_to_silo[p] = sid

    sub = attacks.per_subject_mia_pool(
        federated_model=rel.model,
        pod_data=per_patient,
        shadow_pool=pool,
        subject_units=patient_to_silo,
        n_targets=s.n_targets,
        fpr_targets=s.fpr_targets,
        meta_classifier=s.meta_classifier,
        n_bootstrap=s.n_bootstrap,
        master_seed=s.master_seed,
        namespace=ns + ".subject_mia",
    )

    result = {
        "headline_metric": "worst_subject_tpr_at_fpr",
        "subject_unit": "patient",
        "membership_granularity": "silo-conditioned",
        "worst_subject_tpr_at_fpr": sub.worst_subject_tpr_at_fpr,
        "worst_subject_tpr_ci": [sub.worst_subject_tpr_ci_lower, sub.worst_subject_tpr_ci_upper],
        "median_subject_tpr_at_fpr": sub.median_subject_tpr_at_fpr,
        "fpr_target": sub.fpr_target,
        "n_subjects_swept": sub.n_subjects_swept,
        "worst_target_patient": sub.worst_target_pod,
        "meta_classifier": sub.meta_classifier,
        "analytic_epsilon": s.analytic_epsilon(),
        "role": "required_artefact",
        "note": (
            "Subject-MIA is a required artefact (SUBJECT_MIA_DESIGN.md), NOT the card's "
            "measured_advantage; the card's calibration target stays per-record (RISKCAL-002). "
            "Membership is silo-conditioned because the FL client is the silo."
        ),
    }

    record_path = audit.write_result_record(
        target_dir=s.repo_root / "results" / "sq1_subject",
        attack="mia_per_subject",
        variant=f"SQ-1d__{s.meta_classifier}",
        threat_profile=s.threat_profile,
        dataset={"name": "bloodmnist"},
        config=s.canonical_config(),
        seed_namespace=ns,
        result=result,
    )
    return RunOutput(
        record_path=record_path,
        record={"result": result, "config_hash_sha256": s.config_hash()},
        artefacts={"per_target": sub.per_target},
    )
