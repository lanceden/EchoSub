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
def test_gpu_detection(monkeypatch, devices, cublas, expected):
    monkeypatch.setattr(capabilities, "_load_cublas", lambda: cublas)
    monkeypatch.setitem(
        sys.modules,
        "ctranslate2",
        types.SimpleNamespace(get_cuda_device_count=lambda: devices),
    )
    assert capabilities.whisper_gpu_available() is expected


def test_cublas_is_found_inside_torch_before_nvidia_package(tmp_path, monkeypatch):
    name = "cublas64_12.dll" if sys.platform == "win32" else "libcublas.so.12"
    torch_lib = tmp_path / "torch" / "lib"
    nvidia_bin = tmp_path / "nvidia" / "cublas" / "bin"
    for folder in (torch_lib, nvidia_bin):
        folder.mkdir(parents=True)
        (folder / name).touch()
    (tmp_path / "torch" / "__init__.py").touch()
    # 讓 nvidia 成為一般套件，避免與本機 site-packages 的 nvidia namespace 合併。
    (tmp_path / "nvidia" / "__init__.py").touch()
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "torch", raising=False)
    monkeypatch.delitem(sys.modules, "nvidia", raising=False)

    candidates = capabilities._cublas_candidates()

    assert candidates == [str(torch_lib / name), str(nvidia_bin / name), name]


def test_leftover_folder_is_not_installed(tmp_path, monkeypatch):
    (tmp_path / "echosub_leftover").mkdir()
    monkeypatch.syspath_prepend(str(tmp_path))
    assert capabilities._is_installed("echosub_leftover") is False


def test_local_translator_reports_missing_components(monkeypatch):
    monkeypatch.setattr(translator, "local_model_available", lambda: False)
    local = translator.LocalTransformersTranslator(Settings())
    with pytest.raises(RuntimeError, match="尚未安裝本機離線翻譯元件"):
        local._load_sync()


def test_settings_reports_capabilities(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_routes, "local_model_available", lambda: False)
    monkeypatch.setattr(settings_routes, "whisper_gpu_available", lambda: False)
    monkeypatch.setattr(settings_routes, "local_model_downloaded", lambda _model_id: True)
    app = FastAPI()
    app.state.env_file = tmp_path / ".env"
    app.include_router(settings_routes.router)

    data = TestClient(app).get("/settings").json()

    assert data["local_model_available"] is False
    assert data["whisper_gpu_available"] is False
    assert data["local_model_downloaded"] is True


def _fake_hub(monkeypatch, files):
    hub = types.SimpleNamespace(
        try_to_load_from_cache=lambda _model_id, filename: files.get(filename)
    )
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)


def test_local_model_downloaded_single_file(monkeypatch):
    _fake_hub(monkeypatch, {"config.json": "c"})
    assert capabilities.local_model_downloaded("org/model") is False

    _fake_hub(monkeypatch, {"config.json": "c", "model.safetensors": "w"})
    assert capabilities.local_model_downloaded("org/model") is True


def test_local_model_downloaded_requires_every_shard(monkeypatch, tmp_path):
    index = tmp_path / "index.json"
    index.write_text('{"weight_map": {"a": "1.safetensors", "b": "2.safetensors"}}', encoding="utf-8")
    files = {
        "config.json": "c",
        "model.safetensors.index.json": str(index),
        "1.safetensors": "w",
    }
    _fake_hub(monkeypatch, files)
    assert capabilities.local_model_downloaded("org/model") is False

    _fake_hub(monkeypatch, {**files, "2.safetensors": "w"})
    assert capabilities.local_model_downloaded("org/model") is True
