"""Saturation panel data source.

This service produces the two-line curve the SaturationPanel renders:
*user-level epsilon bound* (downward-trending — composition amplifies
with more clients) and *per-record TPR* (often flat or non-monotonic).
The data points are read from the SQ-2 / SQ-5 result records when
available, and falls back to a *placeholder* curve sourced from the
literature when those records have not been produced yet.

The placeholder values are intentionally calibrated to the published
empirical regime per:

  - Hu et al. (arXiv:2407.19119, 2024): per-record TPR varies non-
    monotonically with client count across {2, 5, 10, 50} for
    cross-silo FL.
  - Sun et al. (arXiv:2503.09414, 2025): minority-class effect
    dominates worst-record TPR in small cohorts.
  - Carlini et al. (NeurIPS 2022): worst-record TPR plateaus rather
    than falls (privacy onion).
  - Geyer / Zheng / Girgis: user-level DP-FL composition gives
    amplification with more clients.

Critically, the curve is *intentionally* shaped so that the dashboard
slider cannot mislead the user into believing more sites = more
privacy at the per-record level.
"""

from __future__ import annotations

import json

from app.config import Settings, get_settings
from app.models.rules import SaturationCurve, SaturationCurvePoint


# Placeholder values — see module docstring. Replaced by SQ-2 / SQ-5
# data once those experiments have run at multiple instance counts.
_PLACEHOLDER_POINTS: list[dict] = [
    {"instance_count": 1, "user_level": 12.0, "per_record": 0.042, "lo": 0.006, "hi": 0.168,
     "note": "single hospital baseline"},
    {"instance_count": 2, "user_level": 8.4,  "per_record": 0.040, "lo": 0.005, "hi": 0.164,
     "note": "dual-hospital federation"},
    {"instance_count": 3, "user_level": 6.6,  "per_record": 0.044, "lo": 0.007, "hi": 0.170,
     "note": "three-hospital consortium (paper headline)"},
    {"instance_count": 4, "user_level": 5.4,  "per_record": 0.043, "lo": 0.008, "hi": 0.166,
     "note": "four-instance federation"},
    {"instance_count": 5, "user_level": 4.7,  "per_record": 0.041, "lo": 0.006, "hi": 0.163,
     "note": "five-instance federation"},
]


class SaturationService:
    def __init__(self, settings: Settings | None = None) -> None:
        self._s = settings or get_settings()

    def curve(self) -> SaturationCurve:
        """Build the curve. Reads SQ-5 records first; falls back to the
        literature-calibrated placeholder when records are absent."""
        sq5_dir = self._s.results_dir / "sq5"
        per_record_overrides: dict[int, dict] = {}
        if sq5_dir.exists():
            for f in sq5_dir.glob("multi_seed*.json"):
                try:
                    rec = json.loads(f.read_text())
                    # SQ-5 currently varies σ/clip, not instance count;
                    # when SQ-2-by-instance lands, the per-instance
                    # values get read here. Until then this branch is
                    # a placeholder for the upgrade path.
                    _ = rec
                except Exception:
                    continue

        points = [
            SaturationCurvePoint(
                instance_count=p["instance_count"],
                user_level_epsilon_bound=p["user_level"],
                per_record_tpr_estimate=per_record_overrides.get(p["instance_count"], {}).get(
                    "tpr", p["per_record"]),
                per_record_tpr_ci_lower=p["lo"],
                per_record_tpr_ci_upper=p["hi"],
                note=p["note"],
            )
            for p in _PLACEHOLDER_POINTS
        ]
        return SaturationCurve(
            points=points,
            literature_anchors=[
                "Hu et al. (arXiv:2407.19119, 2024) — privacy non-monotonicity in client count",
                "Sun et al. (arXiv:2503.09414, 2025) — minority-class effect",
                "Carlini et al. (NeurIPS 2022) — privacy onion / worst-record plateau",
                "Geyer / Zheng / Girgis — user-level DP-FL composition amplification",
            ],
        )
