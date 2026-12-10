"""Start-up: build every part, connect the parts, and create the web app.

Run it with:

    python -m chat_api
"""

from __future__ import annotations

import logging
import secrets
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__
from .api import build_router
from .auth import Authenticator
from .cache import SemanticCache
from .config import API_PREFIX, DATA_DIR, WEB_DIR, Settings
from .db import Database
from .embeddings import VectorStore
from .errors import ApiError
from .flags import Flags
from .guardrails import Guardrails
from .handlers import HandoffHandler, RagHandler, ReasoningHandler, RulesHandler, ToolHandler
from .handoff import Handoffs
from .llm import build_gateway
from .pipeline import Pipeline
from .quota import Quota, RateLimiter
from .rag import KnowledgeBase
from .router import Router
from .seed import seed_knowledge, seed_reference_data
from .telemetry import EventBus, log
from .tools import CommerceBackend, Tools
from .util import uuid7


class Services:
    """Every part of the service, built once and shared by all requests."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.db = Database(settings.db_path)
        self.flags = Flags(self.db)
        get_flag = self.flags.get_flag

        self.vectors = VectorStore()
        self.bus = EventBus(self.db)
        self.gateway = build_gateway(settings, get_flag)
        self.knowledge = KnowledgeBase(self.db, self.vectors, self.bus, get_flag)
        self.cache = SemanticCache(self.db, self.vectors, self.bus, get_flag)
        self.guardrails = Guardrails(get_flag, self.vectors, self.gateway)
        self.backend = CommerceBackend(DATA_DIR)
        self.tools = Tools(self.backend)
        self.router = Router(get_flag, self.gateway, self.knowledge)
        self.quota = Quota(self.db, get_flag)
        self.limiter = RateLimiter()
        self.handoffs = Handoffs(self.db, self.bus)
        self.auth = Authenticator(self.db)
        self.pipeline = Pipeline(
            db=self.db, get_flag=get_flag, quota=self.quota, guardrails=self.guardrails, cache=self.cache,
            router=self.router, knowledge=self.knowledge, handoffs=self.handoffs, bus=self.bus,
            rules=RulesHandler(self.tools),
            tools=ToolHandler(self.tools),
            rag=RagHandler(self.tools, self.knowledge, self.gateway, self.db, get_flag),
            reasoning=ReasoningHandler(self.tools, self.knowledge, self.gateway, self.db, get_flag),
            handoff=HandoffHandler(self.tools, self.handoffs, self.gateway, self.db),
        )
        self.ready = False

    async def start(self) -> None:
        """Load demo data and fill the in-memory search indexes."""
        seed_reference_data(self.db)
        seeded = await seed_knowledge(self.db, self.knowledge, DATA_DIR) if self.settings.seed_demo_data else 0
        if not seeded:
            self.knowledge.rebuild_index()
        self.cache.rebuild_index()
        self.ready = True
        log("service.started", provider=self.settings.llm_provider, documents_seeded=seeded,
            chunks=self.vectors.count("kb_chunks"), cache_entries=self.vectors.count("semantic_cache"))

    def stop(self) -> None:
        self.ready = False
        self.db.close()


class RequestContext:
    """Gives every request a request ID and a trace ID, and echoes the request ID."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        supplied = dict(scope["headers"]).get(b"x-request-id", b"").decode("latin-1").strip()
        request_id = supplied[:128] if supplied else uuid7()
        state = scope.setdefault("state", {})
        state["request_id"] = request_id
        state["trace_id"] = secrets.token_hex(16)

        async def send_with_id(message) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []), (b"x-request-id", request_id.encode("latin-1"))]
            await send(message)

        await self.app(scope, receive, send_with_id)


def _problem(request: Request, error: ApiError) -> JSONResponse:
    trace_id = getattr(request.state, "trace_id", "")
    return JSONResponse(error.body(trace_id), status_code=error.status, headers=error.headers,
                        media_type="application/problem+json")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    services = Services(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await services.start()
        yield
        services.stop()

    app = FastAPI(title="AI Support Chatbot", version=__version__, lifespan=lifespan,
                  docs_url=f"{API_PREFIX}/docs", openapi_url=f"{API_PREFIX}/openapi.json", redoc_url=None)
    app.state.services = services
    app.add_middleware(RequestContext)
    app.include_router(build_router(services), prefix=API_PREFIX)

    @app.exception_handler(ApiError)
    async def on_api_error(request: Request, error: ApiError) -> JSONResponse:
        return _problem(request, error)

    @app.exception_handler(StarletteHTTPException)
    async def on_http_error(request: Request, error: StarletteHTTPException) -> JSONResponse:
        if error.status_code == 404:
            return _problem(request, ApiError(404, "not_found", "No such resource."))
        if error.status_code == 405:
            return _problem(request, ApiError(405, "validation_error", "This method is not allowed here."))
        return _problem(request, ApiError(error.status_code, "validation_error", str(error.detail)))

    @app.exception_handler(Exception)
    async def on_unexpected_error(request: Request, error: Exception) -> JSONResponse:
        log("request.failed", trace_id=getattr(request.state, "trace_id", ""), error=repr(error))
        return _problem(request, ApiError(500, "internal_error", "Something went wrong on our side."))

    # The three demo screens.
    pages = {"/": "index.html", "/agent": "agent.html", "/admin": "admin.html"}
    for path, filename in pages.items():
        def page(filename: str = filename) -> FileResponse:
            return FileResponse(WEB_DIR / filename)

        app.add_api_route(path, page, methods=["GET"], include_in_schema=False)
    if (WEB_DIR / "static").is_dir():
        app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")
    return app


def run() -> None:
    """Entry point of `python -m chat_api`."""
    import os

    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    uvicorn.run(create_app(), host=os.getenv("MVP_HOST", "127.0.0.1"), port=int(os.getenv("MVP_PORT", "8000")),
                log_level="warning")
