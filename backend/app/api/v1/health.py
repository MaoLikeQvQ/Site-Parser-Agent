from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str


router = APIRouter(tags=["系统"])


@router.get(
    "/health",
    response_model=HealthResponse,
    operation_id="health_v1",
    summary="检查后端状态",
)
async def health() -> HealthResponse:
    return HealthResponse(status="ok", service="agent-learning-backend")
