"""GET /api/pods — federation queries."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from app.models.pod import PodDetail, PodSummary
from app.services.pods_service import PodsService


class PodsRouter:
    """Class-based view for pod-federation queries."""

    def __init__(self, service: PodsService | None = None) -> None:
        self._service = service or PodsService()
        self.router = APIRouter(prefix="/api/pods", tags=["pods"])
        self._register()

    # ── Dependency factory ───────────────────────────────────────────────

    def _service_dep(self) -> PodsService:
        return self._service

    # ── Routes ───────────────────────────────────────────────────────────

    def _register(self) -> None:
        @self.router.get("", response_model=list[PodSummary])
        def list_pods(
            instance_index: int | None = Query(None, ge=0, le=4),
            expected_inclusion: bool | None = Query(None),
            limit: int | None = Query(None, ge=1, le=2000),
            service: PodsService = Depends(self._service_dep),
        ) -> list[PodSummary]:
            try:
                return service.list_summaries(
                    instance_index=instance_index,
                    expected_inclusion=expected_inclusion,
                    limit=limit,
                )
            except FileNotFoundError as exc:
                raise HTTPException(status_code=503, detail=str(exc))

        @self.router.get("/{subject_id}", response_model=PodDetail)
        def get_pod(
            subject_id: str,
            service: PodsService = Depends(self._service_dep),
        ) -> PodDetail:
            try:
                return service.detail(subject_id)
            except KeyError as exc:
                raise HTTPException(status_code=404, detail=str(exc))
            except FileNotFoundError as exc:
                raise HTTPException(status_code=503, detail=str(exc))

    def attach(self, app) -> None:
        app.include_router(self.router)
