"""FastAPI application entrypoint serving the Stage 5 API and static NOC console."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from api.routes import router

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = PROJECT_ROOT / "static"


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    application = FastAPI(
        title="DigiPlus RAN Operations Console API",
        description="Read-only API serving processed mobile network KPI analytics, incidents, sleeping cells, heatmap, and data gaps.",
        version="1.0.0",
    )
    application.include_router(router)

    if STATIC_DIR.exists():
        application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

        @application.get("/", include_in_schema=False)
        def serve_console() -> FileResponse:
            return FileResponse(str(STATIC_DIR / "index.html"))

    return application


app = create_app()
