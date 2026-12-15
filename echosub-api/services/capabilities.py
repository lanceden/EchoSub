"""偵測目前 Python 環境具備哪些選用元件（桌面版內建 Python 不含 torch 與 CUDA 函式庫）。"""

from __future__ import annotations

import ctypes
import importlib.util
import logging
import sys
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger(__name__)

LOCAL_MODEL_UNAVAILABLE_MESSAGE = (
    "此版本未包含本機離線翻譯元件，請在「設定」改用 OpenAI / Ollama 相容 API、"
    "Anthropic Claude 或 Google Gemini"
)


def _is_installed(module: str) -> bool:
    try:
        spec = importlib.util.find_spec(module)
    except (ImportError, ValueError):
        return False
    # 解除安裝後殘留的空資料夾會被當成 namespace package，origin 為 None
    return spec is not None and spec.origin is not None


def local_model_available() -> bool:
    """是否能執行本機離線翻譯模型（只檢查是否安裝，不實際載入 torch）。"""
    return _is_installed("torch") and _is_installed("transformers")


def _load_cublas() -> bool:
    """載入 CTranslate2 需要的 cuBLAS 12；載入後 CTranslate2 便能以名稱找到它。"""
    name = "cublas64_12.dll" if sys.platform == "win32" else "libcublas.so.12"
    candidates: list[str] = []
    nvidia = importlib.util.find_spec("nvidia")
    for root in (nvidia.submodule_search_locations or []) if nvidia else []:
        for sub in ("bin", "lib"):
            path = Path(root) / "cublas" / sub / name
            if path.is_file():
                candidates.append(str(path))
    candidates.append(name)
    for candidate in candidates:
        try:
            ctypes.CDLL(candidate)
            return True
        except OSError:
            continue
    return False


@lru_cache(maxsize=1)
def whisper_gpu_available() -> bool:
    """Whisper 能否使用 GPU。torch 會附帶 CUDA 函式庫，優先以它判斷；
    沒有 torch 或只是 CPU 版時，再直接詢問 CTranslate2。"""
    if _is_installed("torch"):
        try:
            import torch

            if torch.cuda.is_available():
                return True
        except Exception:
            logger.debug("無法以 torch 偵測 CUDA", exc_info=True)
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0 and _load_cublas()
    except Exception:
        return False
