"""POST /api/rules/* — rule-engine evaluation."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from app.models.rules import CardEvaluationResult, SubjectProjectionResult
from app.services.rules_service import RulesService


class ScopePreviewRequest(BaseModel):
    scope: list[str] = Field(
        default_factory=list,
        description="Hypothetical consent.scope grants to evaluate, e.g. "
                    "['read:imaging-slice', 'participation-log:append-only'].",
    )


class RulesRouter:
    def __init__(self, service: RulesService | None = None) -> None:
        self._service = service or RulesService()
        self.router = APIRouter(prefix="/api/rules", tags=["rules"])
        self._register()

    def _service_dep(self) -> RulesService:
        return self._service

    def _register(self) -> None:
        @self.router.get("/catalog")
        def catalog() -> dict:
            """The rule catalogue — what each rule checks, the method, and why its
            severity, so a reviewer can interrogate *how* risk is assigned without
            reading the engine source. Single source: app.services.rule_catalog."""
            from app.services.rule_catalog import catalog_payload
            return catalog_payload()

        @self.router.post("/evaluate-card", response_model=CardEvaluationResult)
        def evaluate_card(
            overrides: dict | None = None,
            service: RulesService = Depends(self._service_dep),
        ) -> CardEvaluationResult:
            return service.evaluate_card(overrides)

        @self.router.get("/project-residual/{subject_id}",
                         response_model=SubjectProjectionResult)
        def project_residual(
            subject_id: str,
            service: RulesService = Depends(self._service_dep),
        ) -> SubjectProjectionResult:
            try:
                return service.project_subject(subject_id)
            except KeyError as exc:
                raise HTTPException(status_code=404, detail=str(exc))

        @self.router.get("/scope-requirements")
        def scope_requirements(
            service: RulesService = Depends(self._service_dep),
        ) -> dict:
            """What SOLID-SCOPE-001 checks for the current card: the full
            primitive→required-scope map, which primitives this card
            declares, and the scope grants this card's architecture needs."""
            return service.scope_requirements()

        @self.router.post("/scope-preview/{subject_id}",
                          response_model=SubjectProjectionResult)
        def scope_preview(
            subject_id: str,
            body: ScopePreviewRequest,
            service: RulesService = Depends(self._service_dep),
        ) -> SubjectProjectionResult:
            """Governance tab's "try a different consent grant" control:
            re-run the gate for a real subject under a hypothetical scope,
            without writing anything to disk or to the live CSS instance."""
            try:
                return service.preview_scope(subject_id, body.scope)
            except KeyError as exc:
                raise HTTPException(status_code=404, detail=str(exc))

    def attach(self, app) -> None:
        app.include_router(self.router)
