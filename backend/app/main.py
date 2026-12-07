"""站点解析 Agent 的 HTTP 入口，只装配当前使用的服务。"""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.docs import get_api_reference
from app.api.v1.router import api_router
from app.site_agent.agent.runtime import SiteAgentService
from app.site_agent.config import SiteSettings


OPENAPI_TAGS = [
    {"name": "站点解析", "description": "自主接入影视资源网站，验证并复用本地解析规则。"},
    {
        "name": "系统",
        "description": "检查后端存活状态，并读取协议版本与当前能力。",
    },
]


def create_app() -> FastAPI:
    site_agent = SiteAgentService(SiteSettings.from_env())

    @asynccontextmanager
    async def lifespan(app):
        yield
        site_agent.close()

    app = FastAPI(
        title="影视站点解析 Agent API",
        description="自主探索网站，验证并保存本地影视资源解析适配器。",
        lifespan=lifespan,
        version="0.1.0",
        docs_url=None,
        redoc_url=None,
        openapi_tags=OPENAPI_TAGS,
    )

    @app.get("/docs", include_in_schema=False)
    async def scalar_api_reference():
        return get_api_reference(app.openapi_url)

    app.state.site_agent = site_agent
    app.include_router(api_router, prefix="/api/v1")
    return app


app = create_app()
