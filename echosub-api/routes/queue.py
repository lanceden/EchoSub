"""批次佇列 API 路由。"""

from __future__ import annotations

from pathlib import Path
import uuid

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel

from config import get_data_dir, get_settings
from services.queue import QueueManager
from services.youtube import extract_playlist_entries

router = APIRouter()


class PlaylistQueueRequest(BaseModel):
    url: str
    source_lang: str | None = None
    target_lang: str | None = None


class PathsQueueRequest(BaseModel):
    file_paths: list[str]
    source_lang: str | None = None
    target_lang: str | None = None


class ReorderQueueRequest(BaseModel):
    item_ids: list[str]


def _get_queue(request: Request) -> QueueManager:
    queue: QueueManager | None = getattr(request.app.state, "queue", None)
    if queue is None:
        raise HTTPException(status_code=503, detail="佇列服務尚未初始化")
    return queue


@router.get("/queue")
async def list_queue(request: Request):
    """取得目前所有批次佇列項目與進度。"""
    queue = _get_queue(request)
    return {"items": queue.list_items()}


@router.post("/queue/playlist")
async def enqueue_playlist(request: Request, body: PlaylistQueueRequest):
    """展開 YouTube 播放清單（或網址）並批次加入背景佇列。"""
    url = body.url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="請提供有效的影片或播放清單網址")

    settings = get_settings()
    src = body.source_lang or settings.source_lang
    tgt = body.target_lang or settings.target_lang

    try:
        entries = await extract_playlist_entries(url)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"解析播放清單失敗：{exc}") from exc

    if not entries:
        raise HTTPException(status_code=400, detail="播放清單內沒有可處理的影片")

    queue = _get_queue(request)
    items = queue.enqueue_items(
        [
            {
                "kind": "url",
                "source_value": entry["url"],
                "title": entry.get("title") or "",
                "source_lang": src,
                "target_lang": tgt,
            }
            for entry in entries
        ]
    )
    return {"items": items, "added": len(items)}


@router.post("/queue/paths")
async def enqueue_local_paths(request: Request, body: PathsQueueRequest):
    """桌面端專用：批次加入本機影音檔路徑至背景佇列（零上傳）。"""
    settings = get_settings()
    src = body.source_lang or settings.source_lang
    tgt = body.target_lang or settings.target_lang

    specs: list[dict] = []
    for raw_path in body.file_paths:
        p = Path(raw_path).expanduser().resolve()
        if not p.is_file():
            raise HTTPException(status_code=404, detail=f"找不到本機檔案：{raw_path}")
        specs.append(
            {
                "kind": "media_path",
                "source_value": str(p),
                "title": p.name,
                "source_lang": src,
                "target_lang": tgt,
            }
        )

    if not specs:
        raise HTTPException(status_code=400, detail="請至少選擇一個影音檔案")

    queue = _get_queue(request)
    items = queue.enqueue_items(specs)
    return {"items": items, "added": len(items)}


@router.post("/queue/upload")
async def enqueue_uploaded_files(
    request: Request,
    files: list[UploadFile] = File(...),
    source_lang: str | None = Query(default=None),
    target_lang: str | None = Query(default=None),
):
    """網頁端專用：批次上傳多個本地影音檔並加入背景佇列。"""
    if not files:
        raise HTTPException(status_code=400, detail="請至少選擇一個檔案")

    settings = get_settings()
    src = source_lang or settings.source_lang
    tgt = target_lang or settings.target_lang

    queue_dir = get_data_dir() / ".jobs_cache" / "queue_uploads"
    queue_dir.mkdir(parents=True, exist_ok=True)

    specs: list[dict] = []
    for upload in files:
        filename = upload.filename or "media.mp4"
        suffix = Path(filename).suffix or ".mp4"
        dest = queue_dir / f"{uuid.uuid4().hex[:12]}{suffix}"
        written = 0
        with dest.open("wb") as out:
            while chunk := await upload.read(4 * 1024 * 1024):
                out.write(chunk)
                written += len(chunk)
        if written == 0:
            dest.unlink(missing_ok=True)
            continue
        specs.append(
            {
                "kind": "media_upload",
                "source_value": str(dest),
                "title": filename,
                "source_lang": src,
                "target_lang": tgt,
            }
        )

    if not specs:
        raise HTTPException(status_code=400, detail="上傳的檔案不可為空")

    queue = _get_queue(request)
    items = queue.enqueue_items(specs)
    return {"items": items, "added": len(items)}


@router.post("/queue/{item_id}/retry")
async def retry_queue_item(request: Request, item_id: str):
    """重試失敗或已取消的佇列項目（支援斷點續譯）。"""
    queue = _get_queue(request)
    item = await queue.retry_item(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="找不到指定的佇列項目")
    return {"item": item}


@router.post("/queue/reorder")
async def reorder_queue_items(request: Request, body: ReorderQueueRequest):
    """調整待執行佇列項目順序。"""
    queue = _get_queue(request)
    return {"items": queue.reorder_pending(body.item_ids)}


@router.delete("/queue/completed")
async def clear_completed_queue(request: Request):
    """清除所有已完成、已取消與失敗的佇列紀錄。"""
    queue = _get_queue(request)
    deleted = queue.clear_completed()
    return {"deleted": deleted}


@router.delete("/queue/{item_id}")
async def delete_queue_item(request: Request, item_id: str):
    """取消執行中項目或移除單筆佇列項目。"""
    queue = _get_queue(request)
    ok = await queue.delete_or_cancel_item(item_id)
    if not ok:
        raise HTTPException(status_code=404, detail="找不到指定的佇列項目")
    return {"deleted": True, "item_id": item_id}
