"""GET /api/results, /api/gradient-inversion — provenance / reproducibility surface."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.models.round import RoundConfig
from app.services.provenance import ProvenanceService


class ProvenanceRouter:
    def __init__(self, service: ProvenanceService | None = None) -> None:
        self._service = service or ProvenanceService()
        self.router = APIRouter(prefix="/api", tags=["provenance"])
        self._register()

    def _service_dep(self) -> ProvenanceService:
        return self._service

    def _register(self) -> None:
        @self.router.get("/results")
        def results(service: ProvenanceService = Depends(self._service_dep)) -> dict:
            return service.list_records()

        @self.router.get("/gradient-inversion")
        def gradient_inversion(service: ProvenanceService = Depends(self._service_dep)) -> dict:
            return service.gradient_inversion_curve()

        @self.router.post("/repro/check")
        def repro_check(config: RoundConfig,
                        service: ProvenanceService = Depends(self._service_dep)) -> dict:
            """Config hash for a dialled-in config + whether its deployment knobs
            match a committed record — the reproducibility story, interactively."""
            return service.match_config(config)

    def attach(self, app) -> None:
        app.include_router(self.router)
