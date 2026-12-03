"""FastAPI que expõe os casos de uso do MAC Performance."""

from __future__ import annotations

import base64
from contextlib import asynccontextmanager
import io
import logging
import re
import secrets
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

import backend.mac_api.repositories.data_repository as data_repository
from backend.mac_api.api_serialization import gps_preview_to_dict, gps_result_to_dict
from backend.mac_api.modules.athletes.athlete_service import create_athlete, deactivate_athlete, reactivate_athlete, update_athlete
from backend.mac_api.modules.gps.gps_import_service import import_gps_documents, prepare_gps_documents, preview_gps_documents
from backend.mac_api.modules.jumps.jump_service import (
    DuplicateJumpCollectionError, JumpCollection, create_jump_collection,
    delete_jump_collection, extract_jump_workbook, import_jump_rows,
    prepare_jump_rows, preview_jump_import, update_jump_collection,
)
from backend.mac_api.modules.thermography.legacy_thermography import extract_document, validate_athlete_rows
from backend.mac_api.core.settings import api_key, cors_origins, setting
from backend.mac_api.modules.thermography.thermography_analysis_service import (
    analyze_thermography_view, extract_thermography_scale,
)
from backend.mac_api.modules.thermography.thermography_service import (
    DuplicateThermographyError,
    LegacyThermographyRecord,
    MissingThermographyMeasuresError,
    save_image_thermography,
    save_legacy_thermography,
)
from .schemas import (
    AthleteCreated, AthleteInput, GpsPayload, JumpCollectionInput,
    JumpRowsPayload, LegacyImport, LegacyValidation, ThermographyInput,
)


def extract_uploaded_pdfs(files: list[tuple[str, bytes]]) -> list[dict[str, Any]]:
    # img2table/Numba inicializam o OCR; não bloquear a abertura de toda a API.
    from backend.mac_api.modules.gps.gps_extraction import extract_uploaded_pdfs as extract
    return extract(files)


def require_api_key(
    x_api_key: Annotated[str | None, Header()] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    expected = api_key()
    if expected and (not x_api_key or not secrets.compare_digest(x_api_key, expected)):
        raise HTTPException(status_code=401, detail="Chave da API inválida ou ausente.")
    from backend.mac_api.modules.google_auth import enabled, valid_session
    if enabled() and not valid_session(authorization.removeprefix("Bearer ") if authorization else None):
        raise HTTPException(status_code=401, detail="Entre com a conta Google do MAC.")


from backend.mac_api.core.maintenance import normal_operation
router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_api_key), Depends(normal_operation)])
from backend.mac_api.modules.thermography.operations import router as processing_router
from backend.mac_api.modules.thermography.archive_routes import router as archive_router
router.include_router(archive_router)
from backend.mac_api.modules.analytics.operations import OPERATIONS as ANALYTICS
from backend.mac_api.modules.thermography.operations import ProcessingInput, ProcessingOutput
from backend.mac_api.core.wire import encode, decode


@router.post('/analytics/{operation}', response_model=ProcessingOutput, tags=['Indicadores'])
def analytics(operation: str, payload: ProcessingInput):
    if operation not in ANALYTICS:
        raise HTTPException(status_code=404, detail='Indicador desconhecido.')
    try:
        return {'result': encode(ANALYTICS[operation](*decode(payload.args), **decode(payload.kwargs)))}
    except (KeyError, TypeError) as error:
        raise ValueError('Parâmetros de indicador inválidos.') from error


@router.post('/athletes/match', tags=['Atletas'])
def match_athlete(payload: dict[str, Any]):
    from backend.mac_api.modules.athletes.athlete_matching import unique_matching_athlete_id
    return {'athlete_id': unique_matching_athlete_id(payload.get('name'), data_repository.list_athletes())}


@router.post('/gps/editor-rows', tags=['GPS'])
def gps_editor_rows(payload: dict[str, Any]):
    from backend.mac_api.modules.gps.gps_import_service import extracted_rows_to_gps_view
    return extracted_rows_to_gps_view(payload.get('filename', ''), payload.get('rows', []), data_repository.list_athletes())


@router.get("/athletes", tags=["Atletas"])
def athletes() -> list[dict[str, Any]]:
    return data_repository.list_athletes()


@router.get("/athletes/{athlete_id}", tags=["Atletas"])
def athlete(athlete_id: int) -> dict[str, Any]:
    record = data_repository.get_athlete(athlete_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Atleta não encontrado.")
    return record


@router.post("/athletes", response_model=AthleteCreated, status_code=201, tags=["Atletas"])
def athlete_create(payload: AthleteInput) -> dict[str, int]:
    athlete_id = create_athlete(**payload.model_dump())
    return {"id_atleta": athlete_id}


@router.put("/athletes/{athlete_id}", status_code=204, tags=["Atletas"])
def athlete_update(athlete_id: int, payload: AthleteInput) -> None:
    update_athlete(athlete_id, **payload.model_dump())


@router.patch("/athletes/{athlete_id}/deactivate", status_code=204, tags=["Atletas"])
def athlete_deactivate(athlete_id: int) -> None:
    deactivate_athlete(athlete_id)


@router.patch("/athletes/{athlete_id}/reactivate", status_code=204, tags=["Atletas"])
def athlete_reactivate(athlete_id: int) -> None:
    reactivate_athlete(athlete_id)


@router.get("/players/dashboard", tags=["Painel"])
def dashboard() -> dict[str, Any]:
    return data_repository.player_dashboard_data()


@router.get("/jumps", tags=["Medições"])
def jumps() -> list[dict[str, Any]]:
    return data_repository.jump_records()


@router.get("/jumps/collections", tags=["Saltos"])
def jump_collection_list() -> list[dict[str, Any]]:
    return data_repository.jump_collections()


def _jump_collection(payload: JumpCollectionInput) -> JumpCollection:
    return JumpCollection(**payload.model_dump())


@router.post("/jumps/collections", status_code=201, tags=["Saltos"])
def jump_collection_create(payload: JumpCollectionInput) -> dict[str, int]:
    return {"inserted_measurements": create_jump_collection(_jump_collection(payload))}


@router.put(
    "/jumps/collections/{athlete_id}/{collected_at}", tags=["Saltos"]
)
def jump_collection_update(
    athlete_id: int, collected_at: date, payload: JumpCollectionInput
) -> dict[str, int]:
    return {
        "inserted_measurements": update_jump_collection(
            athlete_id, collected_at, _jump_collection(payload)
        )
    }


@router.delete(
    "/jumps/collections/{athlete_id}/{collected_at}", tags=["Saltos"]
)
def jump_collection_delete(athlete_id: int, collected_at: date) -> dict[str, int]:
    return {
        "deleted_measurements": delete_jump_collection(athlete_id, collected_at)
    }


@router.post("/jumps/import/extract", tags=["Saltos"])
async def jump_import_extract(
    files: Annotated[list[UploadFile], File()],
) -> list[dict[str, Any]]:
    athletes = data_repository.list_athletes()
    results = []
    for item in files:
        results.append(await run_in_threadpool(
            extract_jump_workbook, await item.read(),
            item.filename or "saltos.xlsx", athletes,
        ))
    return results


def _jump_preview_dict(item: Any) -> dict[str, Any]:
    row = item.row
    return {
        "arquivo": row.filename, "aba": row.sheet, "linha": row.row_number,
        "athlete_id": row.athlete_id, "jogador": row.athlete,
        "nome_reconhecido": row.recognized_name,
        "data_coleta": row.collected_at,
        **{name.lower(): row.measurements.get(name) for name in (
            "CMJ1", "CMJ2", "CMJ3", "MAIOR_CMJ",
            "SJ1", "SJ2", "SJ3", "MAIOR_SJ",
        )},
        "status": item.status, "erros": list(item.errors),
    }


@router.post("/jumps/import/preview", tags=["Saltos"])
def jump_import_preview(payload: JumpRowsPayload) -> list[dict[str, Any]]:
    return [
        _jump_preview_dict(item)
        for item in preview_jump_import(prepare_jump_rows(payload.rows))
    ]


@router.post("/jumps/import", status_code=201, tags=["Saltos"])
def jump_import_confirm(payload: JumpRowsPayload) -> dict[str, int]:
    result = import_jump_rows(prepare_jump_rows(payload.rows))
    return {
        "inserted_collections": result.inserted_collections,
        "inserted_measurements": result.inserted_measurements,
        "duplicate_collections": result.duplicate_collections,
        "conflicts": result.conflicts,
    }


@router.get("/gps", tags=["GPS"])
def gps() -> list[dict[str, Any]]:
    return data_repository.gps_records()


@router.post("/gps/extract", tags=["GPS"])
async def gps_extract(files: Annotated[list[UploadFile], File()]) -> list[dict[str, Any]]:
    inputs = [(item.filename or "relatorio.pdf", await item.read()) for item in files]
    return await run_in_threadpool(extract_uploaded_pdfs, inputs)


@router.post("/gps/preview", tags=["GPS"])
def gps_preview(payload: GpsPayload) -> list[dict[str, Any]]:
    prepared = prepare_gps_documents(payload.documents)
    return [gps_preview_to_dict(item) for item in preview_gps_documents(prepared)]


@router.post("/gps/import", tags=["GPS"])
def gps_import(payload: GpsPayload) -> list[dict[str, Any]]:
    prepared = prepare_gps_documents(payload.documents)
    return [gps_result_to_dict(item) for item in import_gps_documents(prepared)]


@router.get("/thermography", tags=["Termografia"])
def thermography_history(athlete_id: int | None = Query(default=None)) -> list[dict[str, Any]]:
    return data_repository.thermography_history(athlete_id)


@router.post("/thermography/scale", tags=["Termografia"])
async def thermography_scale(
    file: Annotated[UploadFile, File()],
) -> dict[str, float]:
    return await run_in_threadpool(
        extract_thermography_scale, await file.read()
    )


@router.post("/thermography/analyze", tags=["Termografia"])
async def thermography_analyze(
    file: Annotated[UploadFile, File()],
    view: Annotated[str, Form()],
    minimum_temperature: Annotated[float, Form()],
    maximum_temperature: Annotated[float, Form()],
    threshold: Annotated[float, Form()],
) -> dict[str, Any]:
    content = await file.read()
    return await run_in_threadpool(
        analyze_thermography_view, content, view=view,
        minimum_temperature=minimum_temperature,
        maximum_temperature=maximum_temperature, threshold=threshold,
    )


@router.post("/thermography", status_code=201, tags=["Termografia"])
def thermography_create(payload: ThermographyInput) -> dict[str, int]:
    count = save_image_thermography(**payload.model_dump())
    return {"inserted_measurements": count}


def _page_to_json(page: dict[str, Any]) -> dict[str, Any]:
    result = {key: value for key, value in page.items() if key != "diagnostic"}
    image = page.get("diagnostic")
    if image is not None:
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        result["diagnostic_png"] = base64.b64encode(buffer.getvalue()).decode("ascii")
    return result


@router.post("/thermography/legacy/extract", tags=["Termografia"])
async def legacy_extract(files: Annotated[list[UploadFile], File()]) -> list[dict[str, Any]]:
    result = []
    llama_key = setting("LLAMA_CLOUD_API_KEY")
    for item in files:
        content = await item.read()
        extraction = await run_in_threadpool(
            extract_document, content, item.filename or "documento",
            api_key=llama_key,
        )
        result.append({
            "filename": item.filename,
            "used_fallback": extraction.used_fallback,
            "fallback_reason": extraction.fallback_reason,
            "pages": [_page_to_json(page) for page in extraction.pages],
        })
    return result


@router.post("/thermography/legacy/validate-athletes", tags=["Termografia"])
def legacy_validate(payload: LegacyValidation) -> list[dict[str, Any]]:
    return validate_athlete_rows(payload.rows, data_repository.list_athletes())


@router.post("/thermography/legacy/import", status_code=201, tags=["Termografia"])
def legacy_import(payload: LegacyImport) -> dict[str, int]:
    records = [LegacyThermographyRecord(**item.model_dump()) for item in payload.records]
    return {"inserted_measurements": save_legacy_thermography(records)}


_SYNC_WRITES = (
    re.compile(r'^POST /api/v1/(?:athletes|gps/import|jumps/collections|jumps/import|thermography|thermography/legacy/import|thermography/analyses|thermography/analyses/register|thermography/drafts)$'),
    re.compile(r'^(?:PUT|PATCH) /api/v1/athletes/\d+(?:/(?:deactivate|reactivate))?$'),
    re.compile(r'^(?:PUT|DELETE) /api/v1/jumps/collections/\d+/\d{4}-\d{2}-\d{2}$'),
    re.compile(r'^PUT /api/v1/thermography/analyses/\d+/\d{4}-\d{2}-\d{2}/[0-9a-fA-F-]+$'),
)


def _is_sync_write(method: str, path: str) -> bool:
    return any(pattern.fullmatch(f'{method} {path}') for pattern in _SYNC_WRITES)


class _SyncWriteMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or not _is_sync_write(scope['method'], scope['path']):
            await self.app(scope, receive, send)
            return
        status_code = None

        async def watched_send(message):
            nonlocal status_code
            if message['type'] == 'http.response.start':
                status_code = message['status']
            await send(message)

        await self.app(scope, receive, watched_send)
        if status_code is not None and status_code < 300:
            try:
                from backend.mac_api.modules.backups.auto_sync import mark_dirty
                mark_dirty()
            except Exception as error:
                logging.getLogger(__name__).error('Registro local salvo; agendamento da sincronização falhou: %s', type(error).__name__)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    from backend.mac_api.modules.backups.auto_sync import start_worker, stop_worker
    handle = start_worker()
    try:
        yield
    finally:
        stop_worker(handle)


def create_app() -> FastAPI:
    from backend.mac_api.core.database import validate_database_target
    validate_database_target()
    app = FastAPI(
        title="MAC Performance API",
        version="1.0.0",
        description="API dos cadastros, medições e análises do protótipo MAC Performance.",
        lifespan=_lifespan,
    )

    app.add_middleware(_SyncWriteMiddleware)
    from backend.mac_api.modules.google_auth import router as google_auth_router
    app.include_router(google_auth_router)
    origins = cors_origins()
    if origins:
        app.add_middleware(
            CORSMiddleware, allow_origins=origins, allow_credentials=True,
            allow_methods=["*"], allow_headers=["*"],
        )

    @app.exception_handler(DuplicateJumpCollectionError)
    async def duplicate_jump_handler(
        _request: Any, error: DuplicateJumpCollectionError
    ) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(error)})

    @app.exception_handler(DuplicateThermographyError)
    async def duplicate_handler(_request: Any, error: DuplicateThermographyError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(error)})

    @app.exception_handler(MissingThermographyMeasuresError)
    async def missing_thermal_measures_handler(_request: Any, _error: MissingThermographyMeasuresError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail":
            'O banco local de termografia está desatualizado. Aplique as migrações de zonas e EVA regional '
            'após criar um backup e coordenar a atualização do Drive.'})

    @app.exception_handler(ValueError)
    async def validation_handler(_request: Any, error: ValueError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(error)})

    @app.get("/health", tags=["Infraestrutura"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(router)
    # Processamento puro usa apenas o payload recebido, sem banco ou arquivos
    # persistidos. Mantém autenticação, mas não disputa o bloqueio de manutenção.
    app.include_router(processing_router, prefix='/api/v1', dependencies=[Depends(require_api_key)])
    from backend.mac_api.modules.backups.routes import router as backups_router
    app.include_router(backups_router, prefix='/api/v1', dependencies=[Depends(require_api_key)])
    return app


app = create_app()
