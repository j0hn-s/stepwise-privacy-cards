"""GET /api/chain — hash-chain queries + verification."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from app.models.chain import ChainBlockOut, ChainVerifyResult
from app.services.chain_service import ChainService


class ChainRouter:
    def __init__(self, service: ChainService | None = None) -> None:
        self._service = service or ChainService()
        self.router = APIRouter(prefix="/api/chain", tags=["chain"])
        self._register()

    def _service_dep(self) -> ChainService:
        return self._service

    def _register(self) -> None:
        @self.router.get("", response_model=list[ChainBlockOut])
        def list_blocks(service: ChainService = Depends(self._service_dep)) -> list[ChainBlockOut]:
            return service.list_blocks()

        @self.router.post("/verify", response_model=ChainVerifyResult)
        def verify(service: ChainService = Depends(self._service_dep)) -> ChainVerifyResult:
            return service.verify()

    def attach(self, app) -> None:
        app.include_router(self.router)
