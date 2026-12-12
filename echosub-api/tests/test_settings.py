from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from config import Settings
from routes.settings import router as settings_router
from services.translator import (
    AnthropicTranslator,
    GeminiTranslator,
    TranslatorBackend,
    create_translator,
)


class DummyTranslator(TranslatorBackend):
    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.load_called = False

    @property
    def backend_name(self) -> str:
        return self.settings.translator_backend

    @property
    def model_name(self) -> str:
        if self.settings.translator_backend == "openai":
            return self.settings.openai_model
        if self.settings.translator_backend == "anthropic":
            return self.settings.anthropic_model
        if self.settings.translator_backend == "gemini":
            return self.settings.gemini_model
        return self.settings.local_model_id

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

        # 3b) 關閉思考預設為 false，可開啟，且更新其他欄位時不會被重設
        assert update_model_only.json()["settings"]["openai_disable_thinking"] is False
        enable_flag = client.post(
            "/settings",
            json={"translator_backend": "openai", "openai_disable_thinking": True},
        )
        assert enable_flag.json()["settings"]["openai_disable_thinking"] is True
        keep_flag = client.post(
            "/settings",
            json={"translator_backend": "openai", "openai_model": "gpt-4.1-mini"},
        )
        assert keep_flag.json()["settings"]["openai_disable_thinking"] is True
        reset_flag = client.post(
            "/settings",
            json={"translator_backend": "openai", "openai_disable_thinking": False},
        )
        assert reset_flag.json()["settings"]["openai_disable_thinking"] is False

        # 4) 切換到 anthropic (Claude) 模式並設定 API Key，之後更新模型不應清空 key
        save_claude = client.post(
            "/settings",
            json={
                "translator_backend": "anthropic",
                "anthropic_base_url": "https://api.anthropic.com",
                "anthropic_api_key": "sk-ant-test-9876",
                "anthropic_model": "claude-haiku-4-5",
            },
        )
        assert save_claude.status_code == 200
        assert save_claude.json()["health"]["backend"] == "anthropic"
        assert save_claude.json()["health"]["model_status"] == "ready"
        assert save_claude.json()["settings"]["anthropic_api_key_set"] is True
        assert save_claude.json()["settings"]["anthropic_api_key_preview"] == "sk-...876"

        update_claude_model = client.post(
            "/settings",
            json={
                "translator_backend": "anthropic",
                "anthropic_model": "claude-sonnet-4-5",
            },
        )
        assert update_claude_model.status_code == 200
        assert update_claude_model.json()["settings"]["anthropic_model"] == "claude-sonnet-4-5"
        assert update_claude_model.json()["settings"]["anthropic_api_key_preview"] == "sk-...876"

        # 5) 切換到 gemini 模式並設定 API Key，之後更新模型不應清空 key
        save_gemini = client.post(
            "/settings",
            json={
                "translator_backend": "gemini",
                "gemini_api_key": "AIzaSy-test-4321",
                "gemini_model": "gemini-2.5-flash",
            },
        )
        assert save_gemini.status_code == 200
        assert save_gemini.json()["health"]["backend"] == "gemini"
        assert save_gemini.json()["health"]["model_status"] == "ready"
        assert save_gemini.json()["settings"]["gemini_api_key_set"] is True
        assert save_gemini.json()["settings"]["gemini_api_key_preview"] == "AIz...321"

        update_gemini_model = client.post(
            "/settings",
            json={
                "translator_backend": "gemini",
                "gemini_model": "gemini-2.5-pro",
            },
        )
        assert update_gemini_model.status_code == 200
        assert update_gemini_model.json()["settings"]["gemini_model"] == "gemini-2.5-pro"
        assert update_gemini_model.json()["settings"]["gemini_api_key_preview"] == "AIz...321"


def test_create_translator_supports_anthropic():
    settings = Settings(
        translator_backend="anthropic",
        anthropic_api_key="sk-ant-demo",
        anthropic_model="claude-haiku-4-5",
    )
    translator = create_translator(settings)
    assert isinstance(translator, AnthropicTranslator)
    assert translator.backend_name == "anthropic"
    assert translator.model_name == "claude-haiku-4-5"


def test_create_translator_supports_gemini():
    settings = Settings(
        translator_backend="gemini",
        gemini_api_key="AIzaSy-demo",
        gemini_model="gemini-4-hydrogen",
    )
    translator = create_translator(settings)
    assert isinstance(translator, GeminiTranslator)
    assert translator.backend_name == "gemini"
    assert translator.model_name == "gemini-4-hydrogen"


def test_list_provider_models_fetches_all_three_backends(tmp_path: Path):
    import httpx

    captured_requests: list[tuple[str, dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append((str(request.url), dict(request.headers)))
        if "anthropic" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "claude-haiku-5-5", "display_name": "Claude Haiku 5.5"},
                        {"id": "claude-sonnet-5-5", "display_name": "Claude Sonnet 5.5"},
                    ]
                },
            )
        if "generativelanguage" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "models/gemini-4-hydrogen", "displayName": "Gemini 4 Hydrogen"},
                        {"id": "models/gemini-4-carbon"},
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": "ali6parmak/hy-mt1.5:1.8b"},
                    {"id": "qwen3:8b"},
                ]
            },
        )

    app = FastAPI()
    app.state.env_file = tmp_path / ".env"
    app.state.translator_factory = DummyTranslator
    app.include_router(settings_router)
    app.state.models_http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    with TestClient(app) as client:
        # 1. OpenAI / Ollama
        res_openai = client.post(
            "/settings/models",
            json={
                "backend": "openai",
                "base_url": "http://localhost:11434/v1",
                "api_key": "ollama",
            },
        )
        assert res_openai.status_code == 200
        assert [m["id"] for m in res_openai.json()["models"]] == [
            "ali6parmak/hy-mt1.5:1.8b",
            "qwen3:8b",
        ]

        # 2. Anthropic without key -> 400
        res_no_key = client.post("/settings/models", json={"backend": "anthropic"})
        assert res_no_key.status_code == 400

        # 3. Anthropic with key
        res_claude = client.post(
            "/settings/models",
            json={
                "backend": "anthropic",
                "base_url": "https://api.anthropic.com",
                "api_key": "sk-ant-test",
            },
        )
        assert res_claude.status_code == 200
        assert res_claude.json()["models"][0] == {
            "id": "claude-haiku-5-5",
            "label": "Claude Haiku 5.5 (claude-haiku-5-5)",
        }

        # 4. Gemini strips models/ prefix
        res_gemini = client.post(
            "/settings/models",
            json={
                "backend": "gemini",
                "api_key": "AIza-test",
            },
        )
        assert res_gemini.status_code == 200
        assert [m["id"] for m in res_gemini.json()["models"]] == [
            "gemini-4-hydrogen",
            "gemini-4-carbon",
        ]
        assert captured_requests[1][1].get("x-api-key") == "sk-ant-test"
        assert captured_requests[2][1].get("authorization") == "Bearer AIza-test"
