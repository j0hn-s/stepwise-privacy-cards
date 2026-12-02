"""SQ-5 — scalar epsilon vs empirical worst-record ordering.

The paper's headline (C4): does ranking deployments by scalar ε agree with
ranking them by the empirical worst-record attack rate? We hold the cross-silo
topology fixed and vary the DP knobs across three operating points
(Loose / Default / Tight, per METHODOLOGY §SQ-5), measure each point's
silo-level analytic ε and its empirical worst-record TPR at FPR=1e-3 (the same
`measure_per_record` SQ-1a uses), and report whether the two orderings agree.

A disagreement is the evidence that scalar ε is not the privacy score — the
thesis the YAPS card's three first-class ε quantities plus the empirical
`measured_advantage` exist to make legible (framework C2 ↔ instance C3).
"""

from __future__ import annotations

from dataclasses import replace

from flta_eval import audit
from flta_eval.runners.output import RunOutput
from flta_eval.runners.registry import register
from flta_eval.runners.spec import RunSpec
from flta_eval.runners.sq1_per_record import measure_per_record

# Three operating points over a fixed topology (METHODOLOGY §SQ-5).
SQ5_CONFIGS: dict[str, dict] = {
    "loose": {"noise_multiplier": 0.3, "clip_norm": 10.0},
    "default": {"noise_multiplier": 1.1, "clip_norm": 1.0},
    "tight": {"noise_multiplier": 2.5, "clip_norm": 1.0},
}

SQ5_CAVEATS: list[str] = [
    "Worst-record TPR at FPR=1e-3 is a parametric (LiRA) estimate; resolving 1e-3 needs a "
    "large shadow budget — tutorial scale is illustrative only (CRITIQUE B2).",
    "Membership is silo-conditioned: IN/OUT is by silo, so this is per-record MIA given silo "
    "membership, not pure record memorisation (CRITIQUE B1).",
    "The analytic ε is a loose envelope, not a sound DP guarantee for this mechanism "
    "(CRITIQUE A1/A2); the empirical worst-record TPR is the headline.",
    "Robust ordering claims require non-overlapping CIs and multi-seed stability; see "
    "disagreement_supported and run scripts/multi_seed_sq5.py at paper scale.",
]


def assess_orderings(rows: list[dict]) -> dict:
    """Compare scalar-ε vs empirical worst-record orderings, with CI-based
    statistical support. A disagreement (or agreement) is only reported as
    supported when the worst-record TPR confidence intervals of the configs that
    change rank are disjoint — so we never hang the claim on small-sample noise
    (docs/IMPLEMENTATION_CRITIQUE.md). Pure function of `rows`, hence testable
    without re-running the FL pipeline.
    """
    # Most-private first: scalar by ε ascending, empirical by worst-TPR ascending.
    scalar_order = [r["label"] for r in sorted(rows, key=lambda r: r["analytic_epsilon"])]
    empirical_order = [r["label"] for r in sorted(rows, key=lambda r: r["worst_record_tpr_at_fpr"])]
    orderings_agree = scalar_order == empirical_order

    by_label = {r["label"]: r for r in rows}

    def _disjoint(a: str, b: str) -> bool:
        lo_a, hi_a = by_label[a]["worst_record_tpr_ci"]
        lo_b, hi_b = by_label[b]["worst_record_tpr_ci"]
        return hi_a < lo_b or hi_b < lo_a

    labels = [r["label"] for r in rows]
    pairwise = [
        {"pair": [labels[i], labels[j]], "ci_disjoint": _disjoint(labels[i], labels[j])}
        for i in range(len(labels)) for j in range(i + 1, len(labels))
    ]
    empirical_robust = all(
        _disjoint(empirical_order[k], empirical_order[k + 1])
        for k in range(len(empirical_order) - 1)
    )
    rank_emp = {lab: i for i, lab in enumerate(empirical_order)}
    rank_sca = {lab: i for i, lab in enumerate(scalar_order)}
    swapped = [
        [a, b] for i, a in enumerate(labels) for b in labels[i + 1:]
        if (rank_sca[a] < rank_sca[b]) != (rank_emp[a] < rank_emp[b])
    ]
    disagreement_supported = (not orderings_agree) and bool(swapped) and all(
        _disjoint(a, b) for a, b in swapped
    )

    if orderings_agree:
        verdict = "agree"
    elif disagreement_supported:
        verdict = "disagree (statistically supported: swapped configs' CIs are disjoint)"
    else:
        verdict = "disagree (NOT statistically supported — CIs overlap; illustrative only)"

    return {
        "orderings_agree": orderings_agree,
        "verdict": verdict,
        "empirical_ordering_robust": empirical_robust,
        "disagreement_supported": disagreement_supported,
        "swapped_pairs": swapped,
        "pairwise_ci_disjoint": pairwise,
        "scalar_order_by_epsilon": scalar_order,
        "empirical_order_by_worst_tpr": empirical_order,
    }


@register("sq5")
def run_sq5_scalar(spec: RunSpec) -> RunOutput:
    s = spec.scaled()

    rows: list[dict] = []
    for label, knobs in SQ5_CONFIGS.items():
        variant = replace(s, sq=f"sq5_{label}", **knobs)
        # No chain commit per arm — SQ-5 is about ordering, not evidence.
        m = measure_per_record(variant, commit_chain=False)
        rows.append({
            "label": label,
            "noise_multiplier": knobs["noise_multiplier"],
            "clip_norm": knobs["clip_norm"],
            "analytic_epsilon": variant.analytic_epsilon()["epsilon"],
            "worst_record_tpr_at_fpr": m.mia.worst_record_tpr_at_fpr,
            "worst_record_tpr_ci": [m.mia.worst_record_tpr_ci_lower, m.mia.worst_record_tpr_ci_upper],
            "fpr_target": m.mia.fpr_target,
        })

    result = {
        "headline_metric": "orderings_agree",
        **assess_orderings(rows),
        "rows": rows,
        "fpr_target": min(s.fpr_targets),
        "caveats": SQ5_CAVEATS,
    }

    record_path = audit.write_result_record(
        target_dir=s.repo_root / "results" / "sq5",
        attack="scalar_vs_stepwise",
        variant=f"SQ-5__{s.meta_classifier}",
        threat_profile=s.threat_profile,
        dataset={"name": "bloodmnist"},
        config=s.canonical_config(),
        seed_namespace=s.derived_namespace(),
        result=result,
    )

    return RunOutput(
        record_path=record_path,
        record={"result": result, "config_hash_sha256": s.config_hash()},
        artefacts={"rows": rows},
    )
