"""Rule-engine invocation as a service."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from app.config import Settings, get_settings
from app.models.rules import (
    CardEvaluationResult,
    RuleFinding,
    SubjectProjectionResult,
)


class RulesService:
    def __init__(self, settings: Settings | None = None) -> None:
        self._s = settings or get_settings()

    # ── Internals ────────────────────────────────────────────────────────

    @staticmethod
    def _finding_from_dict(d: dict) -> RuleFinding:
        # flta_eval.rules.Finding.to_dict() emits "title", not "name" — the
        # frontend's RuleEnginePanel already falls back to the catalogue's
        # title when this is blank, which is how a key mismatch here stayed
        # invisible; fixed at the source so the engine's own title is used.
        return RuleFinding(
            rule_id=d["rule_id"],
            severity=d["severity"],
            name=d.get("title", ""),
            detail=d.get("detail", ""),
            references=d.get("references", []),
        )

    # ── Public API ───────────────────────────────────────────────────────

    def evaluate_card(self, card_overrides: dict | None = None) -> CardEvaluationResult:
        """Evaluate the worked-example card (with optional in-memory edits)
        against the FLTA rule engine."""
        from flta_eval import rules as rules_module

        card = json.loads(self._s.card_path.read_text())
        if card_overrides:
            card.update(card_overrides)
        result = rules_module.evaluate_card(card)
        return CardEvaluationResult(
            top_severity=result["top_severity"],
            summary=result["summary"],
            findings=[self._finding_from_dict(f) for f in result["findings"]],
        )

    def project_subject(self, subject_id: str) -> SubjectProjectionResult:
        """Project the worked-example card's residual through one
        subject's pod. Confirms the per-subject rule firings used by
        SQ-2."""
        from flta_eval import rules as rules_module, pods as pods_module

        pod_dir = self._s.pods_dir / subject_id
        if not pod_dir.exists():
            raise KeyError(f"No pod {subject_id!r}")
        pod = pods_module.load_pod(pod_dir)
        card = json.loads(self._s.card_path.read_text())
        now = datetime.now(timezone.utc)
        proj = rules_module.project_residual_for_subject(card, pod, now=now)
        return SubjectProjectionResult(
            subject_id=subject_id,
            included=proj["included"],
            firings=proj["firings"],
            findings=[self._finding_from_dict(f) for f in proj["findings"]],
        )

    def preview_scope(self, subject_id: str, scope: list[str]) -> SubjectProjectionResult:
        """Re-run the governance gate for a real subject under a hypothetical
        consent.scope, without touching anything on disk or on the live CSS
        instance. This is what the Governance tab's "try a different grant"
        control calls — it lets you see SOLID-SCOPE-001 (and every other
        per-subject rule) react to a scope you're considering, live, before
        ever writing it to a real pod."""
        from flta_eval import rules as rules_module, pods as pods_module

        pod_dir = self._s.pods_dir / subject_id
        if not pod_dir.exists():
            raise KeyError(f"No pod {subject_id!r}")
        pod = pods_module.load_pod(pod_dir)
        pod["consent"] = {**pod["consent"], "scope": scope}
        card = json.loads(self._s.card_path.read_text())
        now = datetime.now(timezone.utc)
        proj = rules_module.project_residual_for_subject(card, pod, now=now)
        return SubjectProjectionResult(
            subject_id=subject_id,
            included=proj["included"],
            firings=proj["firings"],
            findings=[self._finding_from_dict(f) for f in proj["findings"]],
        )

    def scope_requirements(self) -> dict:
        """What SOLID-SCOPE-001 actually checks, for the Governance tab to
        render "required vs granted" without hardcoding the mapping twice."""
        from flta_eval import rules as rules_module

        card = json.loads(self._s.card_path.read_text())
        declared = sorted({
            c.get("primitive_id", "") for c in card.get("pet_components") or []
        } | {
            s.get("pet_added", "") for s in card.get("stepwise_chain") or []
        } - {"", "none"})
        return {
            "required_by_primitive": rules_module.REQUIRED_SCOPE_BY_PRIMITIVE,
            "declared_primitives": declared,
            "required_for_this_card": sorted({
                rules_module.REQUIRED_SCOPE_BY_PRIMITIVE[p]
                for p in declared
                if p in rules_module.REQUIRED_SCOPE_BY_PRIMITIVE
            }),
        }
