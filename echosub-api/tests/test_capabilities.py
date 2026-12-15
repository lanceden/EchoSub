import sys
import types

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from config import Settings
from routes import settings as settings_routes
from services import capabilities, transcriber, translator


@pytest.fixture(autouse=True)
def _clear_cache():
    capabilities.whisper_gpu_available.cache_clear()
    yield
    capabilities.whisper_gpu_available.cache_clear()


def _load_with(monkeypatch, *, gpu: bool, **settings):
    """以假的 WhisperModel 載入，回傳實際使用的 (device, compute_type)。"""
    used: dict[str, str] = {}

    def fake_model(_model_id, *, device, compute_type):
        used.update(device=device, compute_type=compute_type)
        return object()

    monkeypatch.setitem(
        sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=fake_model)
    )
    monkeypatch.setattr(transcriber, "whisper_gpu_available", lambda: gpu)
    transcriber.WhisperTranscriber(Settings(**settings))._ensure_loaded_sync()
    return used["device"], used["compute_type"]


def test_auto_device_follows_gpu(monkeypatch):
    auto = {"whisper_device": "auto", "whisper_compute_type": "auto"}
    assert _load_with(monkeypatch, gpu=True, **auto) == ("cuda", "float16")
    assert _load_with(monkeypatch, gpu=False, **auto) == ("cpu", "int8")


def test_explicit_cuda_falls_back_to_cpu(monkeypatch):
    result = _load_with(
        monkeypatch, gpu=False, whisper_device="cuda", whisper_compute_type="float16"
    )
    assert result == ("cpu", "int8")


@pytest.mark.parametrize(
    ("devices", "cublas", "expected"), [(1, True, True), (1, False, False), (0, True, False)]
)
def test_gpu_detection_without_torch(monkeypatch, devices, cublas, expected):
    monkeypatch.setattr(capabilities, "_is_installed", lambda _name: False)
    monkeypatch.setattr(capabilities, "_load_cublas", lambda: cublas)
    monkeypatch.setitem(
        sys.modules,
        "ctranslate2",
        types.SimpleNamespace(get_cuda_device_count=lambda: devices),
    )
    assert capabilities.whisper_gpu_available() is expected


def test_cpu_only_torch_still_checks_ctranslate2(monkeypatch):
    cpu_torch = types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda: False))
    monkeypatch.setitem(sys.modules, "torch", cpu_torch)
    monkeypatch.setattr(capabilities, "_is_installed", lambda _name: True)
    monkeypatch.setattr(capabilities, "_load_cublas", lambda: True)
    monkeypatch.setitem(
        sys.modules, "ctranslate2", types.SimpleNamespace(get_cuda_device_count=lambda: 1)
    )
    assert capabilities.whisper_gpu_available() is True


def test_leftover_folder_is_not_installed(tmp_path, monkeypatch):
    (tmp_path / "echosub_leftover").mkdir()
    monkeypatch.syspath_prepend(str(tmp_path))
    assert capabilities._is_installed("echosub_leftover") is False


def test_local_translator_reports_missing_components(monkeypatch):
    monkeypatch.setattr(translator, "local_model_available", lambda: False)
    local = translator.LocalTransformersTranslator(Settings())
    with pytest.raises(RuntimeError, match="未包含本機離線翻譯元件"):
        local._load_sync()


def test_settings_reports_capabilities(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_routes, "local_model_available", lambda: False)
    monkeypatch.setattr(settings_routes, "whisper_gpu_available", lambda: False)
    app = FastAPI()
    app.state.env_file = tmp_path / ".env"
    app.include_router(settings_routes.router)

    data = TestClient(app).get("/settings").json()

    assert data["local_model_available"] is False
    assert data["whisper_gpu_available"] is False
