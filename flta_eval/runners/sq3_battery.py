"""SQ-3 — composability rule battery.

Runs the rule engine over the 16-chain battery (`flta_eval.chains.build_battery`)
and compares the COMP-* firings against the independently hand-authored
`card/battery_expected.json`. Because the expectations are authored from first
principles (not from the engine), agreement is a meaningful cross-check, not a
tautology. Reports per-rule TPR/TNR over the chains. No FL.
"""

from __future__ import annotations

import json

from flta_eval import audit, chains, rules
from flta_eval.runners.output import RunOutput
from flta_eval.runners.registry import register
from flta_eval.runners.spec import RunSpec

COMP_RULE_IDS = ("COMP-SECAGG-001", "COMP-GRADINV-001", "COMP-TEEMPC-001", "COMP-JURIS-001")


@register("sq3")
def run_sq3_battery(spec: RunSpec) -> RunOutput:
    s = spec.scaled()
    expected_doc = json.loads((s.repo_root / "card" / "battery_expected.json").read_text())
    expected = {c["chain_id"]: set(c["expected_firings"]) for c in expected_doc["chains"]}

    per_chain = []
    n_exact = 0
    # Per-rule confusion over chains (a chain is a positive for rule r if r is expected).
    conf = {r: {"tp": 0, "fp": 0, "fn": 0, "tn": 0} for r in COMP_RULE_IDS}

    for ch in chains.build_battery():
        ev = rules.evaluate_card(ch["card"])
        fired = {f["rule_id"] for f in ev["findings"] if f["rule_id"].startswith("COMP-")}
        exp = expected.get(ch["chain_id"], set())
        n_exact += int(fired == exp)
        per_chain.append({
            "chain_id": ch["chain_id"],
            "expected": sorted(exp),
            "fired": sorted(fired),
            "match": fired == exp,
        })
        for r in COMP_RULE_IDS:
            in_exp, in_fired = r in exp, r in fired
            key = ("tp" if in_fired else "fn") if in_exp else ("fp" if in_fired else "tn")
            conf[r][key] += 1

    def _rate(num, den):
        return (num / den) if den else None

    per_rule = {
        r: {**c,
            "tpr": _rate(c["tp"], c["tp"] + c["fn"]),
            "tnr": _rate(c["tn"], c["tn"] + c["fp"])}
        for r, c in conf.items()
    }
    result = {
        "headline_metric": "battery_exact_match_rate",
        "n_chains": len(per_chain),
        "exact_match": n_exact,
        "battery_exact_match_rate": _rate(n_exact, len(per_chain)),
        "per_rule": per_rule,
        "per_chain": per_chain,
    }

    record_path = audit.write_result_record(
        target_dir=s.repo_root / "results" / "sq3",
        attack="rule_battery",
        variant="SQ-3",
        threat_profile=s.threat_profile,
        dataset={"name": "composability-battery", "battery_version": expected_doc.get("battery_version")},
        config=s.canonical_config(),
        seed_namespace=s.derived_namespace(),
        result=result,
        tolerances={"battery_exact_match_rate": 1.0},
    )
    return RunOutput(record_path=record_path,
                     record={"result": result, "config_hash_sha256": s.config_hash()})
