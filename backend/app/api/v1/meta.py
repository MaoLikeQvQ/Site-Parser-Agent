from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field


class BackendMetaResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    protocol_version: Annotated[
        str, Field(alias="protocolVersion", min_length=1)
    ]
    backend_version: Annotated[
        str, Field(alias="backendVersion", min_length=1)
    ]
    capabilities: list[str]


router = APIRouter(tags=["系统"])


@router.get(
    "/meta",
    response_model=BackendMetaResponse,
    operation_id="meta_v1",
    summary="获取后端元信息",
)
async def meta() -> BackendMetaResponse:
    return BackendMetaResponse(
        protocol_version="1",
        backend_version="0.1.0",
        capabilities=[
            "site-agent.runs",
            "site-agent.adapters",
            "health",
            "meta",
        ],
    )
