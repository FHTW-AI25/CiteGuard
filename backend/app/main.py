"""The FastAPI application, served with `uvicorn app.main:app`.

The settings are validated when this module is imported, so an invalid
configuration (for example AUTH_MODE=dev with ENVIRONMENT=production) stops
uvicorn before it accepts a request.
"""

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api import health
from app.api.errors import Problem, install_error_handlers
from app.settings import Settings

API_PREFIX = "/api/v1"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    app = FastAPI(title="CiteGuard API", version=__version__)
    app.state.settings = settings

    install_error_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Content-Type"],
    )

    api = APIRouter(
        prefix=API_PREFIX,
        responses={
            422: {"model": Problem, "description": "Validation failed"},
            500: {"model": Problem, "description": "Internal error"},
        },
    )
    api.include_router(health.router)
    app.include_router(api)
    return app


app = create_app()
