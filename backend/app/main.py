"""FastAPI application factory."""

from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import api_router
from app.config import REPO_ROOT, settings
from app.db import db_health, init_db
from app.deps import client_ip, is_loopback_request
from app.errors import AppError

logger = logging.getLogger("mpk")


def configure_logging() -> None:
    settings.ensure_dirs()
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    try:
        handlers.append(logging.FileHandler(settings.log_dir / "app.log", encoding="utf-8"))
    except OSError:  # pragma: no cover
        pass
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s :: %(message)s",
        handlers=handlers,
        force=True,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    logger.info("Starting %s v%s (%s)", settings.app_name, settings.app_version, settings.environment)
    try:
        init_db()
        logger.info("Database ready: %s", db_health().get("dialect"))
    except Exception:  # pragma: no cover - startup failure is fatal but logged
        logger.exception("Database initialisation failed")
        raise
    yield
    logger.info("Shutting down")


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Local-first property desk for a Pune real-estate business: WhatsApp and "
            "voice ingestion, AI extraction, data engineering and Text-to-SQL."
        ),
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        started = time.perf_counter()
        path = request.url.path

        # The public website-enquiry endpoint is meant to be called from the
        # business's website (possibly another origin), so it gets its own
        # permissive CORS handling.  It exposes no data and is rate-limited.
        if path.startswith("/api/public/"):
            cors_headers = {
                "access-control-allow-origin": "*",
                "access-control-allow-methods": "POST, OPTIONS",
                "access-control-allow-headers": "content-type",
                "access-control-max-age": "86400",
                "x-request-id": request_id,
            }
            if request.method == "OPTIONS":
                return Response(status_code=204, headers=cors_headers)
            response = await call_next(request)
            for name, value in cors_headers.items():
                response.headers.setdefault(name, value)
            response.headers["vary"] = "origin"
            return response

        # Safety belt for tunnels: the app is designed to be used on the local
        # machine only.  When a public tunnel is connected for Meta/Twilio
        # webhooks, allow ONLY the signed webhook endpoints, a health probe and
        # the website contact form through from non-local clients.  Everything
        # else — property data, contacts, settings, Text-to-SQL, docs, uploaded
        # media — is refused unless the caller presents the configured token.
        if not is_loopback_request(request):
            public = (
                path == "/api/health"
                or path.startswith("/api/webhooks/")
                or path.startswith("/api/public/")
            )
            if not public and settings.access_token:
                supplied = request.headers.get("x-api-token") or request.query_params.get("token")
                public = bool(supplied) and supplied == settings.access_token
            if not public:
                logger.warning("Blocked remote request to %s from %s", path, client_ip(request))
                return JSONResponse(
                    status_code=403,
                    content={
                        "error": {
                            "code": "remote_access_disabled",
                            "message": (
                                "This workspace is local-only. Remote API access requires "
                                "MPK_ACCESS_TOKEN and an X-API-Token header. Only the health, "
                                "webhook and website-form endpoints are publicly reachable."
                            ),
                            "details": None,
                        }
                    },
                    headers={
                        "x-request-id": request_id,
                        "x-content-type-options": "nosniff",
                        "referrer-policy": "no-referrer",
                        "x-frame-options": "DENY",
                    },
                )

        response = await call_next(request)
        elapsed = (time.perf_counter() - started) * 1000
        response.headers["x-request-id"] = request_id
        response.headers["x-response-time-ms"] = f"{elapsed:.0f}"
        response.headers["x-content-type-options"] = "nosniff"
        response.headers["referrer-policy"] = "no-referrer"
        response.headers["x-frame-options"] = "DENY"
        response.headers["permissions-policy"] = "camera=(), microphone=(), geolocation=()"
        # The SPA is a self-contained bundle; give it a strict CSP.  API routes
        # (including the Swagger UI under /api/docs) are exempt because docs load
        # scripts from a CDN.
        if not request.url.path.startswith("/api"):
            response.headers["content-security-policy"] = (
                "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
                "style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; "
                "font-src 'self' data:; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
            )
        if request.url.path.startswith("/api") and elapsed > 2500:
            logger.warning("Slow request %s %s %.0fms", request.method, request.url.path, elapsed)
        return response

    @app.exception_handler(AppError)
    async def app_error_handler(_request: Request, exc: AppError):
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {"code": exc.code, "message": exc.message, "details": exc.details}
            },
        )

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "Some fields are invalid or missing.",
                    "details": exc.errors(),
                }
            },
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(_request: Request, exc: StarletteHTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": f"http_{exc.status_code}",
                    "message": str(exc.detail),
                    "details": None,
                }
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_handler(_request: Request, exc: Exception):  # pragma: no cover
        logger.exception("Unhandled error: %s", exc)
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "internal_error",
                    "message": "Something went wrong on the server. Check data/logs/app.log.",
                    "details": None,
                }
            },
        )

    app.include_router(api_router, prefix="/api")

    # Uploaded WhatsApp media / recordings are served read-only.
    app.mount("/media", StaticFiles(directory=str(settings.media_dir)), name="media")

    frontend_dist = REPO_ROOT / "frontend" / "dist"
    if frontend_dist.exists():
        assets = frontend_dist / "assets"
        if assets.exists():
            app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa_fallback(full_path: str):
            candidate = (frontend_dist / full_path).resolve()
            try:
                candidate.relative_to(frontend_dist.resolve())
            except ValueError:
                return JSONResponse(status_code=404, content={"error": {"code": "not_found", "message": "Not found"}})
            if full_path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(frontend_dist / "index.html")

    else:

        @app.get("/", include_in_schema=False)
        async def no_frontend():
            return JSONResponse(
                {
                    "message": f"{settings.app_name} API is running. Build the frontend with "
                    "`npm run build` in frontend/, or use the Vite dev server.",
                    "api_docs": "/api/docs",
                }
            )

    return app


app = create_app()
