"""桌面版與擴充套件靠 /health 的 app 欄位辨識埠上的服務是不是 EchoSub。"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.mark.parametrize("path", ["/health", "/"])
def test_health_identifies_echosub(path: str, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ECHOSUB_DATA_DIR", str(tmp_path))
    import main

    # 不用 with：避免觸發 lifespan（不初始化資料庫與模型）
    res = TestClient(main.app).get(path)

    assert res.status_code == 200
    assert res.json()["app"] == "echosub"
