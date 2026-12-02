"""FastAPI application entry point."""

import os
import sqlite3
from contextlib import asynccontextmanager

from anyio import to_thread
from fastapi import FastAPI

from parley import __version__
from parley.core import config
from parley.core.config import configure_runtime
from parley.core.observability import configure_logging
from parley.db.connection import init_db
from parley.services import auth, speech

from .api.errors import install_error_handlers
from .api.middleware import LocalOnlyMiddleware, RequestContextMiddleware
from .api.router import router


def _protect_data_dir():
    """Practice records, recordings and API keys: readable by this account only."""
    config.DATA.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(config.DATA, 0o700)
    except OSError:
        pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_runtime()
    configure_logging()
    _protect_data_dir()
    # Sync routes run in AnyIO's worker threads; model and speech calls can
    # hold one for a minute, so allow more than the default 40 at once.
    to_thread.current_default_thread_limiter().total_tokens = 100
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
    try:
        speech.purge_all_accounts()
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
    app.add_middleware(RequestContextMiddleware)  # added last = outermost
    install_error_handlers(app)
    app.include_router(router)
    return app


app = create_app()
