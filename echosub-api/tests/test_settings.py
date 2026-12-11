from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from config import Settings
from routes.settings import router as settings_router
from services.translator import TranslatorBackend


class DummyTranslator(TranslatorBackend):
    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.load_called = False

    @property
    def backend_name(self) -> str:
        return self.settings.translator_backend

    @property
    def model_name(self) -> str:
        return (
            self.settings.openai_model
            if self.settings.translator_backend == "openai"
            else self.settings.local_model_id
        )

    async def load(self) -> None:
        self.load_called = True
        self.status = "ready"

    async def translate(
        self,
        text: str,
        *,
        source_lang: str,
        target_lang: str,
        prev_text: str | None = None,
        next_text: str | None = None,
    ) -> str:
        return text


def test_settings_unconfigured_then_save_without_auto_download(tmp_path: Path):
    env_file = tmp_path / ".env"
    app = FastAPI()
    app.state.env_file = env_file
    app.state.translator_factory = DummyTranslator
    app.include_router(settings_router)

    with TestClient(app) as client:
        # 1) 尚未建立 .env 前，configured 必為 False
        res = client.get("/settings")
        assert res.status_code == 200
        assert res.json()["configured"] is False

        # 2) 儲存 local 模式且 load_now=False，不應觸發模型下載／載入
        save_local = client.post(
            "/settings",
            json={
                "translator_backend": "local",
                "local_model_id": "tencent/HY-MT1.5-1.8B",
                "whisper_model_id": "small",
                "load_now": False,
            },
        )
        assert save_local.status_code == 200
        payload = save_local.json()
        assert payload["settings"]["configured"] is True
        assert payload["settings"]["whisper_model_id"] == "small"
        assert payload["health"]["model_status"] == "idle"
        assert app.state.translator.load_called is False
        assert env_file.is_file()

        # 3) 切換到 openai 模式並設定 API Key，之後省略 key 更新其他欄位不應清空 key
        save_api = client.post(
            "/settings",
            json={
                "translator_backend": "openai",
                "openai_base_url": "https://api.openai.com/v1",
                "openai_api_key": "sk-test-secret-1234",
                "openai_model": "gpt-4o-mini",
            },
        )
        assert save_api.status_code == 200
        assert save_api.json()["health"]["model_status"] == "ready"
        assert save_api.json()["settings"]["openai_api_key_preview"] == "sk-...234"

        update_model_only = client.post(
            "/settings",
            json={
                "translator_backend": "openai",
                "openai_model": "gpt-4.1-mini",
            },
        )
        assert update_model_only.status_code == 200
        assert update_model_only.json()["settings"]["openai_model"] == "gpt-4.1-mini"
        assert update_model_only.json()["settings"]["openai_api_key_preview"] == "sk-...234"
