"""尋找 ffmpeg：優先使用 imageio-ffmpeg 隨附的版本（桌面版內建），找不到時再用系統的 ffmpeg。"""

from __future__ import annotations

import logging
import shutil
from functools import lru_cache

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def find_ffmpeg() -> str | None:
    try:
        import imageio_ffmpeg

        # 隨附版本確定含有轉碼所需的 libx264；也會先參考 IMAGEIO_FFMPEG_EXE 環境變數
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        logger.debug("找不到 imageio-ffmpeg 隨附的 ffmpeg，改用系統路徑", exc_info=True)
    return shutil.which("ffmpeg")


def ffmpeg_options() -> dict[str, str]:
    """yt-dlp 合併影音軌時需要 ffmpeg；檔名含 ffmpeg 即可被 yt-dlp 辨識。"""
    location = find_ffmpeg()
    return {"ffmpeg_location": location} if location else {}
