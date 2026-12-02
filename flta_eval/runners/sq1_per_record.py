"""SQ-1a — per-record membership inference against the released model.

Carlini-style shadow-pool LiRA (with an RMIA option) over the cross-silo
topology: each shadow is a full cross-silo FL run on a random subset of silos,
and a target record's IN/OUT split is by its silo's membership in the shadow's
training subset. The headline metric is worst-record TPR at FPR=1e-3, which is
the card's `risk_calibration.measured_advantage` (per-record only — subject-MIA
stays a separate artefact, SUBJECT_MIA_DESIGN.md).

This is the controlled baseline: `apply_device_profiles` is left at its default
(False), so every silo trains under the base config and the shadow pool's single
config preserves shadow-target parity. SQ-7 varies the device mix on top.
"""

from __future__ import annotations

from dataclasses import dataclass

from flta_eval import attacks, audit, fl
from flta_eval.runners.chain import chain_dir_for, commit_rounds_to_chain
from flta_eval.runners.output import RunOutput
from flta_eval.runners.registry import register
from flta_eval.runners.spec import RunSpec
from flta_eval.runners.train import ReleaseRun, train_release


@dataclass
class PerRecordMeasurement:
    """The reusable per-record MIA measurement (shared by SQ-1a, SQ-1d, SQ-5)."""

    rel: ReleaseRun
    pool: list
    mia: attacks.MIAResult | None
    chain_blocks: list


def measure_per_record(
    spec: RunSpec, *, commit_chain: bool = True, do_mia: bool = True
) -> PerRecordMeasurement:
    """Train the released cross-silo model and build the shadow pool (and, by
    default, run per-record MIA).

    The single train+shadow measurement SQ-1a, SQ-1d, and SQ-5 share, so the
    surfaces report the same numbers from the same code. Each shadow is a full
    cross-silo FL run on a random silo subset; a target's IN/OUT split is by its
    silo's membership in the shadow's training subset. `do_mia=False` returns the
    released model + shadow pool without the per-record pass (SQ-1d reuses the
    pool for subject-MIA).
    """
    ns = spec.derived_namespace()

    rel = train_release(spec)
    chain_blocks = commit_rounds_to_chain(spec, rel) if commit_chain else []

    fl_train_fn = fl.make_shadow_train_fn(rel.ds["input_dim"], rel.ds["n_classes"])
    # Under the SQ-7 device treatment, the shadows must mirror the released
    # model's per-silo device configs + dropout, else the LiRA IN/OUT
    # distributions are miscalibrated. Off otherwise (SQ-1a/5 baseline).
    device_kw: dict = {}
    if spec.apply_device_profiles:
        device_kw = {
            "configs_per_client": rel.silo_data.configs_per_client,
            "dropout_rates_per_client": rel.silo_data.dropout_rate_per_record,
        }
    pool = attacks.build_shadow_pool(
        pod_data=rel.silo_data.pod_data,
        X_test=rel.ds["X_test"],
        y_test=rel.ds["y_test"],
        fl_train_fn=fl_train_fn,
        fl_config=spec.base_fl_config(),
        n_shadows=spec.n_shadow,
        silo_outage_rate=spec.silo_outage_rate,
        master_seed=spec.master_seed,
        namespace=ns + ".shadow_pool",
        progress=True,   # live "shadow pool: s/n trained" so long runs show progress
        **device_kw,
    )
    mia = None
    if do_mia:
        mia = attacks.per_record_mia_pool(
            federated_model=rel.model,
            pod_data=rel.silo_data.pod_data,
            shadow_pool=pool,
            n_targets=spec.n_targets,
            fpr_targets=spec.fpr_targets,
            meta_classifier=spec.meta_classifier,
            n_bootstrap=spec.n_bootstrap,
            master_seed=spec.master_seed,
            namespace=ns + ".mia",
        )
    return PerRecordMeasurement(rel=rel, pool=pool, mia=mia, chain_blocks=chain_blocks)


def _subgroup_breakdown(mia: attacks.MIAResult) -> dict:
    """Lift the per-class MIA strata into a card-ready subgroup breakdown that
    flags the most-exposed stratum relative to the worst-record headline. Strata
    are the (non-sensitive) cell-type classes — the demonstrator for "are some
    groups systematically more exposed?" (paper §3). Real demographic strata are
    governed future work (HOLISTIC_RISK_AND_SUBGROUPS.md §D)."""
    strata = [
        {"subgroup": str(c), "worst_tpr": v.get("worst_tpr"),
         "mean_tpr": v.get("mean_tpr"), "n_targets": v.get("n_targets")}
        for c, v in sorted(mia.per_class.items())
    ]
    rated = [s for s in strata if s["worst_tpr"] is not None]
    most_exposed = max(rated, key=lambda s: s["worst_tpr"], default=None)
    headline = mia.worst_record_tpr_at_fpr or 0.0
    return {
        "stratum_kind": "bloodmnist_cell_type_class",
        "stratum_note": "non-sensitive stand-in for demographic subgroups (governed future work)",
        "strata": strata,
        "most_exposed_subgroup": most_exposed["subgroup"] if most_exposed else None,
        "most_exposed_worst_tpr": most_exposed["worst_tpr"] if most_exposed else None,
        "exposure_concentrated": bool(most_exposed and headline > 0
                                      and most_exposed["worst_tpr"] >= headline * 0.99),
    }


@register("sq1a")
def run_sq1a_per_record(spec: RunSpec) -> RunOutput:
    s = spec.scaled()
    ns = s.derived_namespace()

    m = measure_per_record(s)
    rel, pool, mia, chain_blocks = m.rel, m.pool, m.mia, m.chain_blocks

    # Audit-trailed result record. Headline = empirical worst-record TPR;
    #    the silo-level analytic ε is reported alongside (resolved O1).
    result = {
        "headline_metric": "worst_record_tpr_at_fpr",
        "worst_record_tpr_at_fpr": mia.worst_record_tpr_at_fpr,
        "worst_record_tpr_ci": [mia.worst_record_tpr_ci_lower, mia.worst_record_tpr_ci_upper],
        "median_tpr_at_fpr": mia.median_tpr_at_fpr,
        "fpr_target": mia.fpr_target,
        "n_targets_swept": mia.n_targets_swept,
        "worst_target_silo": mia.worst_target_pod,
        "meta_classifier": mia.meta_classifier,
        "per_class": {str(k): v for k, v in mia.per_class.items()},
        # Card-ready subgroup breakdown: WHO bears the risk, not just the max.
        # Strata here are the non-sensitive cell-type classes — a methodological
        # stand-in for demographic subgroups (governed future work; see
        # docs/specifications/HOLISTIC_RISK_AND_SUBGROUPS.md and paper §3).
        "subgroup_breakdown": _subgroup_breakdown(mia),
        "analytic_epsilon": s.analytic_epsilon(),
        "n_shadows": len(pool),
        "final_test_accuracy": rel.round_records[-1].test_accuracy if rel.round_records else None,
        "evidence": {
            "calibration": {
                "location": "results/sq1/ (this result record)",
                "evidence_class": "reproducible-record",
            },
            "training_rounds": {
                "location": str(chain_dir_for(s).relative_to(s.repo_root)),
                "evidence_class": "hash-chain-committed",
                "n_blocks": len(chain_blocks),
            },
        },
    }

    record_path = audit.write_result_record(
        target_dir=s.repo_root / "results" / "sq1",
        attack="mia_per_record",
        variant=f"SQ-1a__{s.meta_classifier}",
        threat_profile=s.threat_profile,
        dataset={"name": "bloodmnist", "n_classes": rel.ds["n_classes"]},
        config=s.canonical_config(),
        seed_namespace=ns,
        result=result,
        tolerances={"target_advantage": 0.03},
    )

    return RunOutput(
        record_path=record_path,
        record={"result": result, "config_hash_sha256": s.config_hash()},
        artefacts={"per_target": mia.per_target, "silo_sizes": rel.plan.silo_sizes},
    )
