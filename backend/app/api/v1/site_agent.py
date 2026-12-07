import hashlib
import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from playwright.sync_api import Error as BrowserError

from app.site_agent.adapters.quickjs import CONFIG_FILE, SCRIPT_FILE, quickjs_spec, render_quickjs_file
from app.site_agent.agent.provider import ModelError
from app.site_agent.agent.runtime import BusyError
from app.site_agent.schemas import RunRequest, AdapterCall


router = APIRouter(prefix="/site-agent", tags=["站点解析"])


def service(request: Request):
    return request.app.state.site_agent


@router.get("/config", summary="读取 AI 配置状态（不含密钥和接口地址）")
def config(request: Request):
    return service(request).settings.public()


@router.post("/runs", status_code=202, summary="默认只返回搜索列表；首次接入或脚本失效时由 AI 验证与修复")
def start(payload: RunRequest, request: Request):
    try:
        return service(request).start(payload)
    except ModelError as error:
        raise HTTPException(503, str(error)) from None
    except BusyError as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None


@router.get("/runs", summary="查询最近的接入任务")
def runs(request: Request):
    return service(request).store.list_runs()


@router.get("/runs/{id_}", summary="读取任务状态及逐步执行记录")
def run(id_: str, request: Request):
    try:
        return service(request).store.get_run(id_)
    except KeyError:
        raise HTTPException(404, "任务不存在。") from None


@router.post("/runs/{id_}/cancel", summary="请求取消任务")
def cancel(id_: str, request: Request):
    try:
        return service(request).cancel(id_)
    except KeyError:
        raise HTTPException(404, "任务不存在。") from None


@router.get("/adapters", summary="列出已验证的本地适配器")
def adapters(request: Request):
    return [
        {**adapter, "quickjs_export": True} if quickjs_spec(adapter) else adapter
        for adapter in service(request).store.adapters()
    ]


@router.post("/adapters/{id_}/call", summary="按需调用 search/detail/line/resolve，解析失效时触发修复")
def call(id_: str, payload: AdapterCall, request: Request):
    try:
        result = service(request).call(id_, payload)
        return JSONResponse(result, status_code=202) if result.get("status") == "repairing" else result
    except KeyError:
        raise HTTPException(404, "适配器不存在。") from None
    except BusyError as error:
        raise HTTPException(409, str(error)) from None
    except ModelError as error:
        raise HTTPException(503, "脚本需要重新解析，但尚未配置可用 AI 接口。请检查后端环境配置。") from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    except (BrowserError, RuntimeError):
        raise HTTPException(502, "站点请求或浏览器执行失败，请检查网络、浏览器安装和站点规则。") from None


@router.get("/adapters/{id_}/files/{kind}", summary="下载规则、Python、Node.js 或 QuickJS 站源文件")
def file(id_: str, kind: str, request: Request):
    if not re.fullmatch(r"[a-f0-9]{32}", id_) or kind not in (
        "recipe.json", "adapter.py", "adapter.mjs", "package.json", SCRIPT_FILE, CONFIG_FILE,
    ):
        raise HTTPException(404, "文件不存在。")
    try:
        data = service(request).store.adapter(id_)
    except KeyError:
        raise HTTPException(404, "适配器不存在。") from None
    if kind in (SCRIPT_FILE, CONFIG_FILE):
        spec = quickjs_spec(data)
        if spec is None:
            raise HTTPException(404, "该站点暂无 QuickJS 导出。")
        return Response(
            render_quickjs_file(spec, kind),
            media_type="text/javascript" if kind == SCRIPT_FILE else "application/json",
            headers={"Content-Disposition": f'attachment; filename="{kind}"'},
        )
    path = service(request).store.root / "adapters" / id_ / kind
    if not path.is_file():
        raise HTTPException(404, "本地文件缺失。")
    checksum = {"adapter.mjs": "node_script_sha256", "package.json": "node_package_sha256"}.get(kind)
    if checksum and hashlib.sha256(path.read_bytes()).hexdigest() != data.get(checksum):
        raise HTTPException(409, "Node.js 导出文件与保存版本不一致，请重新导出。")
    return FileResponse(path, filename=kind)
