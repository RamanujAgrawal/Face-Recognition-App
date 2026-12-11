import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import database
from app.api.routes import router
from app.config import settings
from app.models import ApiError
from app.services.cleanup_service import periodic_cleanup_loop
from app.services.face_service import face_service

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings.temp_dir.mkdir(parents=True, exist_ok=True)
    database.init_db()
    face_service.load_model()

    stop_event = asyncio.Event()
    cleanup_task = asyncio.create_task(periodic_cleanup_loop(stop_event))
    logger.info("Application startup complete (temp_dir=%s).", settings.temp_dir)
    try:
        yield
    finally:
        stop_event.set()
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="Face-Based Google Drive Photo Extractor API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "Content-Length", "X-Session-Cleared"],
)


@app.exception_handler(ApiError)
async def api_error_handler(_: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "code": exc.code},
    )


@app.get("/")
@app.get("/health")
async def lightweight_health() -> dict[str, str]:
    return {"status": "ok"}


app.include_router(router)
