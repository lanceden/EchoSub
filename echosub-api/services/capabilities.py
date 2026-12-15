"""偵測目前 Python 環境具備哪些選用元件（桌面版內建 Python 不含 torch 與 CUDA 函式庫）。"""

from __future__ import annotations

import ctypes
import importlib.util
import sys
from functools import lru_cache
from pathlib import Path

LOCAL_MODEL_UNAVAILABLE_MESSAGE = (
    "尚未安裝本機離線翻譯元件，請在「設定」安裝，或改用 OpenAI / Ollama 相容 API、"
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


def _cublas_candidates() -> list[str]:
    """cuBLAS 12 可能的位置：torch（CUDA 12 版）自帶、nvidia-cublas-cu12 套件、系統路徑。"""
    name = "cublas64_12.dll" if sys.platform == "win32" else "libcublas.so.12"
    folders: list[Path] = []
    torch_spec = importlib.util.find_spec("torch")
    if torch_spec is not None and torch_spec.origin:
        folders.append(Path(torch_spec.origin).parent / "lib")
    nvidia_spec = importlib.util.find_spec("nvidia")
    if nvidia_spec is not None:
        for root in nvidia_spec.submodule_search_locations or []:
            folders += [Path(root) / "cublas" / "bin", Path(root) / "cublas" / "lib"]
    return [str(folder / name) for folder in folders if (folder / name).is_file()] + [name]


def _load_cublas() -> bool:
    """載入 CTranslate2 需要的 cuBLAS；載入後 CTranslate2 便能以名稱找到它。"""
    for candidate in _cublas_candidates():
        try:
            ctypes.CDLL(candidate)
            return True
        except OSError:
            continue
    return False


def nvidia_gpu_present() -> bool:
    """是否有 CTranslate2 可用的 NVIDIA 顯示卡（不代表 CUDA 函式庫已齊全）。"""
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


@lru_cache(maxsize=1)
def whisper_gpu_available() -> bool:
    """Whisper 能否使用 GPU：需要 NVIDIA 顯示卡與 cuBLAS 12，不需載入 torch。"""
    return nvidia_gpu_present() and _load_cublas()
