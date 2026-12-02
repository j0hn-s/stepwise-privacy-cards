"""Rule-engine Pydantic shapes."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


Severity = Literal["RED", "AMBER", "GREEN", "INFO"]


class RuleFinding(BaseModel):
    rule_id: str
    severity: Severity
    name: str
    detail: str
    references: list[str] = Field(default_factory=list)


class CardEvaluationResult(BaseModel):
    """Output of evaluate_card — the top-line traffic-light verdict + findings."""
    top_severity: Severity
    summary: dict[str, int] = Field(default_factory=dict)
    findings: list[RuleFinding] = Field(default_factory=list)


class SubjectProjectionResult(BaseModel):
    """Output of project_residual_for_subject — what the rule engine
    says about one subject's pod given a card."""
    subject_id: str
    included: bool
    firings: list[str] = Field(default_factory=list)
    findings: list[RuleFinding] = Field(default_factory=list)


class SaturationCurvePoint(BaseModel):
    """One (instance_count, two-axis metric) point on the saturation panel."""
    instance_count: int
    user_level_epsilon_bound: float          # downward-trending composition bound
    per_record_tpr_estimate: float           # often flat / non-monotonic
    per_record_tpr_ci_lower: float
    per_record_tpr_ci_upper: float
    note: str = ""


class SaturationCurve(BaseModel):
    """Full curve. Renders as TWO lines on the SaturationPanel — never
    one. See docs/specifications/DASHBOARD_DESIGN.md §4."""
    points: list[SaturationCurvePoint]
    literature_anchors: list[str] = Field(default_factory=list)
    warning: str = (
        "Per-record privacy is NOT monotonic in instance count "
        "[Hu et al. 2024; Sun et al. 2025]. The user-level epsilon and "
        "per-record TPR are reported separately for this reason."
    )
