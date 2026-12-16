from fastapi import APIRouter, HTTPException

from backend.app.api.dependencies import get_state
from backend.app.schemas.operations import (
    BackupManifest,
    BackupRestoreResult,
    StateExportPayload,
    StateImportRequest,
    StateImportResult,
)
from backend.app.storage.operations import ProductionOperationsService

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.post("/state/export", response_model=StateExportPayload)
async def export_state() -> StateExportPayload:
    return ProductionOperationsService(get_state()).export_state()


@router.post("/state/import", response_model=StateImportResult)
async def import_state(request: StateImportRequest) -> StateImportResult:
    return ProductionOperationsService(get_state()).import_state(request)


@router.post("/backups", response_model=BackupManifest)
async def create_backup() -> BackupManifest:
    return ProductionOperationsService(get_state()).create_backup()


@router.get("/backups", response_model=list[BackupManifest])
async def list_backups() -> list[BackupManifest]:
    return ProductionOperationsService(get_state()).list_backups()


@router.post("/backups/{backup_id}/restore", response_model=BackupRestoreResult)
async def restore_backup(backup_id: str) -> BackupRestoreResult:
    result = ProductionOperationsService(get_state()).restore_backup(backup_id)
    if not result.restored:
        raise HTTPException(status_code=404 if "backup not found" in result.errors else 400, detail=result.model_dump(mode="json"))
    return result
