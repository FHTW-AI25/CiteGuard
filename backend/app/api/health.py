"""Liveness: the process is up and serving requests.

It checks no dependency. A readiness check for PostgreSQL and RabbitMQ can be
added when the API starts using them.
"""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from app import __version__

router = APIRouter(tags=["health"])


class Health(BaseModel):
    status: Literal["ok"]
    version: str


@router.get("/health")
async def health() -> Health:
    return Health(status="ok", version=__version__)
