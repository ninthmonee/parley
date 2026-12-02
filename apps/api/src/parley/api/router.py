"""Combined API router. Static/SPA fallback must stay last."""

from fastapi import APIRouter

from .routes import (auth, conversations, grammar, review, series, settings,
                     stats, system, today, tts)
from .routes import static

router = APIRouter()

router.include_router(system.router)
router.include_router(auth.router)
router.include_router(today.router)
router.include_router(conversations.router)
router.include_router(grammar.router)
router.include_router(series.router)
router.include_router(review.router)
router.include_router(stats.router)
router.include_router(settings.router)
router.include_router(tts.router)

# Keep this last: it owns the catch-all SPA route.
router.include_router(static.router)
