"""GET /api/saturation — two-line saturation curve.

Returns the user-level epsilon bound (downward-trending) and the
per-record TPR (often flat / non-monotonic) for instance counts 1–5.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from app.models.rules import SaturationCurve
from app.services.saturation import SaturationService


class SaturationRouter:
    def __init__(self, service: SaturationService | None = None) -> None:
        self._service = service or SaturationService()
        self.router = APIRouter(prefix="/api/saturation", tags=["saturation"])
        self._register()

    def _service_dep(self) -> SaturationService:
        return self._service

    def _register(self) -> None:
        @self.router.get("", response_model=SaturationCurve)
        def get_curve(
            service: SaturationService = Depends(self._service_dep),
        ) -> SaturationCurve:
            return service.curve()

    def attach(self, app) -> None:
        app.include_router(self.router)
