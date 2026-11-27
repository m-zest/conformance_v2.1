"""Console endpoints for routing. Mounted only when ROUTING_ENABLED is true."""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from ..models import Admin
from ..security import any_role
from .router import router as route_planner

router = APIRouter(prefix="/api/routing", tags=["routing"])


@router.get("/status")
async def status(_: Annotated[Admin, Depends(any_role)]) -> dict[str, Any]:
    """Tiers and prices from the LiteLLM configuration, and whether routing can run."""
    return route_planner.status()
