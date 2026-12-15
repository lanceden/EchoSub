from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from services.components import COMPONENTS, ComponentError, ComponentManager, ComponentSpec


def require_app_request(x_echosub_request: str | None = Header(default=None)) -> None:
    """自訂標頭會觸發 CORS 預檢，避免其他網站在使用者不知情下觸發數 GB 的下載。"""
    if x_echosub_request != "1":
        raise HTTPException(status_code=403, detail="缺少 X-EchoSub-Request 標頭")


router = APIRouter(prefix="/components")


def _manager(request: Request) -> ComponentManager:
    return request.app.state.components


def _spec(component_id: str) -> ComponentSpec:
    spec = COMPONENTS.get(component_id)
    if spec is None:
        raise HTTPException(status_code=404, detail="找不到此元件")
    return spec


@router.get("")
async def list_components(request: Request):
    return await asyncio.to_thread(_manager(request).snapshot)


@router.post("/{component_id}/install", dependencies=[Depends(require_app_request)])
async def install_component(request: Request, component_id: str):
    """在背景下載並安裝元件，以 GET /components 查詢進度。"""
    manager = _manager(request)
    try:
        manager.start_install(_spec(component_id))
    except ComponentError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return manager.snapshot()


@router.delete("/{component_id}/install", dependencies=[Depends(require_app_request)])
async def cancel_component_install(request: Request, component_id: str):
    manager = _manager(request)
    if manager.state(_spec(component_id)) == "installing":
        await manager.cancel_install()
    return manager.snapshot()


@router.delete("/{component_id}", dependencies=[Depends(require_app_request)])
async def remove_component(request: Request, component_id: str):
    """標記移除，下次啟動時刪除檔案。"""
    manager = _manager(request)
    try:
        manager.remove(_spec(component_id))
    except ComponentError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return manager.snapshot()
