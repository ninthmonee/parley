"""FastAPI application entry point."""

import sqlite3
from contextlib import asynccontextmanager

from fastapi import FastAPI

from parley import __version__
from parley.core.config import configure_runtime
from parley.db.connection import init_db
from parley.services import auth

from .api.errors import install_error_handlers
from .api.middleware import LocalOnlyMiddleware
from .api.router import router


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_runtime()
    init_db()
    from parley.services.scenarios import recover_generation_jobs
    try:
        recover_generation_jobs()
    except Exception:
        pass
    try:
        auth.prune_sessions()
    except sqlite3.Error:
        pass
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title='Parley',
        version=__version__,
        lifespan=lifespan,
        docs_url='/api/docs',
        redoc_url='/api/redoc',
        openapi_url='/api/openapi.json',
    )
    app.add_middleware(LocalOnlyMiddleware)
    install_error_handlers(app)
    app.include_router(router)
    return app


app = create_app()
