"""SQ-2 — per-subject metadata fidelity.

Projects the SOLID-* rule family across the whole pod federation and checks the
engine's firings against the hand-authored `expected_firings` in each pod's
`_pod.json`. The claim is integrity of the rule engine over the federation:
zero false inclusions / exclusions, exact firing-set match. No FL — pure rule
evaluation over pod metadata, so it is cheap and deterministic.
"""

from __future__ import annotations

from datetime import datetime, timezone

from flta_eval import audit, pods as pods_module, rules
from flta_eval.runners.output import RunOutput
from flta_eval.runners.registry import register
from flta_eval.runners.spec import RunSpec


@register("sq2")
def run_sq2_fidelity(spec: RunSpec) -> RunOutput:
    s = spec.scaled()
    pods_dir = s.repo_root / "pods"
    now = datetime(2026, 6, 4, 12, 0, 0, tzinfo=timezone.utc)
    card: dict = {}

    total = matches = 0
    per_rule: dict[str, dict[str, int]] = {}
    for d in sorted(pods_dir.glob("persona_*")):
        pod = pods_module.load_pod(d)
        expected = set(pod["_pod"]["expected_firings"])
        actual = set(rules.project_residual_for_subject(card, pod, now=now)["firings"])
        total += 1
        matches += int(actual == expected)
        for r in expected | actual:
            t = per_rule.setdefault(r, {"tp": 0, "fp": 0, "fn": 0})
            if r in expected and r in actual:
                t["tp"] += 1
            elif r in actual:
                t["fp"] += 1
            else:
                t["fn"] += 1

    false_inclusions = sum(t["fp"] for t in per_rule.values())
    false_exclusions = sum(t["fn"] for t in per_rule.values())
    result = {
        "headline_metric": "firing_set_match_rate",
        "n_pods": total,
        "exact_match": matches,
        "firing_set_match_rate": (matches / total) if total else None,
        "false_inclusions": false_inclusions,
        "false_exclusions": false_exclusions,
        "per_rule": per_rule,
    }

    record_path = audit.write_result_record(
        target_dir=s.repo_root / "results" / "sq2",
        attack="metadata_fidelity",
        variant="SQ-2",
        threat_profile=s.threat_profile,
        dataset={"name": "solid-federation", "n_pods": total},
        config=s.canonical_config(),
        seed_namespace=s.derived_namespace(),
        result=result,
        tolerances={"firing_set_match_rate": 1.0},
    )
    return RunOutput(record_path=record_path,
                     record={"result": result, "config_hash_sha256": s.config_hash()})
