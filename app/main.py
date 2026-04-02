"""
app/main.py
────────────
FastAPI application entry point.

Responsibilities:
  - Create and configure the FastAPI app
  - Register CORS middleware
  - Mount all API routers
  - Attach the rate limiter
  - Configure structured logging
  - Expose a health-check endpoint
  - Handle errors without leaking stack traces
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from app.api.routes import agents, auth, tasks
from app.config import get_settings
from app.middleware.rate_limiter import limiter
from app.utils.logger import configure_logging, get_logger

settings = get_settings()
configure_logging(is_production=settings.is_production)
logger = get_logger(__name__)


# ── Lifespan ─────────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("startup", env=settings.APP_ENV)
    yield
    logger.info("shutdown")


# ── App factory ───────────────────────────────────────────────────────────────
def create_app() -> FastAPI:
    app = FastAPI(
        title="Multi-Agent AI Platform",
        description=(
            "Production-ready backend for a multi-agent AI SaaS platform. "
            "LLM calls are routed through OpenRouter. "
            "Agents are powered by CrewAI."
        ),
        version="1.0.0",
        # Hide /docs and /openapi.json in production
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None if settings.is_production else "/redoc",
        openapi_url=None if settings.is_production else "/openapi.json",
        lifespan=lifespan,
    )

    # ── Rate limiter ──────────────────────────────────────────────────────────
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
    app.add_middleware(SlowAPIMiddleware)

    # ── CORS ──────────────────────────────────────────────────────────────────
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    # ── Routers ───────────────────────────────────────────────────────────────
    app.include_router(auth.router)
    app.include_router(tasks.router)
    app.include_router(agents.router)

    # ── Global exception handler (no stack trace leakage) ────────────────────
    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        logger.exception("unhandled_exception", path=request.url.path)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "An internal error occurred. Please try again later."},
        )

    # ── Health check ──────────────────────────────────────────────────────────
    @app.get("/health", tags=["System"], include_in_schema=False)
    async def health():
        return {"status": "ok", "version": "1.0.0"}

    return app


app = create_app()
