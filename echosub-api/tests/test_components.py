import asyncio
import sys
from collections import namedtuple
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from routes.components import router
from services import components
from services.components import COMPONENTS, ComponentError, ComponentManager, DownloadTracker

GPU = COMPONENTS["whisper-gpu"]
HEADERS = {"X-EchoSub-Request": "1"}


@pytest.fixture
def manager(tmp_path: Path, monkeypatch) -> ComponentManager:
    monkeypatch.setattr(components, "components_supported", lambda: True)
    monkeypatch.setattr(components, "nvidia_gpu_present", lambda: True)
    monkeypatch.setattr(sys, "path", list(sys.path))
    return ComponentManager(tmp_path / "components")


def _use_fake_pip(monkeypatch, body: str) -> None:
    """以小段 Python 取代 pip；body 可用 target（安裝目的地）。"""

    def command(_self, _spec, target):
        script = f"import sys, time, pathlib\ntarget = pathlib.Path(sys.argv[1])\n{body}"
        return [sys.executable, "-u", "-c", script, str(target)]

    monkeypatch.setattr(ComponentManager, "_command", command)


def _install(manager: ComponentManager) -> None:
    async def run() -> None:
        manager.start_install(GPU)
        await asyncio.gather(manager._task, return_exceptions=True)

    asyncio.run(run())


def test_install_activates_component(manager, monkeypatch):
    _use_fake_pip(monkeypatch, "target.mkdir(); (target / 'echosub_fake_mod.py').touch()")
    _install(manager)

    assert manager.state(GPU) == "installed"
    assert str(manager.root / GPU.id) in sys.path
    assert [p.name for p in manager.root.iterdir()] == [GPU.id]


def test_failed_install_leaves_nothing_and_reports_error(manager, monkeypatch):
    _use_fake_pip(monkeypatch, "target.mkdir(); print('boom'); sys.exit(1)")
    _install(manager)

    assert manager.state(GPU) == "not_installed"
    assert list(manager.root.iterdir()) == []
    item = next(i for i in manager.snapshot()["components"] if i["id"] == GPU.id)
    assert "下載或安裝失敗" in item["error"]


def test_cancel_stops_process_and_cleans_up(manager, monkeypatch):
    _use_fake_pip(monkeypatch, "target.mkdir(); print('Progress 5 of 10'); time.sleep(60)")

    async def run() -> None:
        manager.start_install(GPU)
        while not manager._message.startswith("正在下載"):
            await asyncio.sleep(0.02)
        with pytest.raises(ComponentError, match="已有元件正在安裝"):
            manager.start_install(GPU)
        await asyncio.wait_for(manager.cancel_install(), timeout=10)

    asyncio.run(run())
    assert manager.state(GPU) == "not_installed"
    assert list(manager.root.iterdir()) == []


def test_outdated_component_is_not_activated(manager):
    target = manager.root / GPU.id
    target.mkdir(parents=True)
    (target / components.STAMP_NAME).write_text("old")

    manager.startup()

    assert manager.state(GPU) == "outdated"
    assert str(target) not in sys.path


def test_remove_takes_effect_on_next_startup(manager, monkeypatch):
    _use_fake_pip(monkeypatch, "target.mkdir()")
    _install(manager)
    manager.remove(GPU)
    assert manager.state(GPU) == "removing"

    ComponentManager(manager.root).startup()

    assert manager.state(GPU) == "not_installed"


def test_insufficient_disk_space(manager, monkeypatch):
    usage = namedtuple("usage", "total used free")(0, 0, 100 * components.MB)
    monkeypatch.setattr(components.shutil, "disk_usage", lambda _path: usage)
    with pytest.raises(ComponentError, match="磁碟空間不足"):
        manager.start_install(GPU)


def test_download_tracker_sums_packages():
    tracker = DownloadTracker(400)
    for line in ("Progress 50 of 100", "Progress 100 of 100", "Progress 0 of 300", "Progress 100 of 300"):
        assert tracker.feed(line)
    assert (tracker.done, tracker.percent) == (200, 50)
    assert not tracker.feed("Collecting torch")


def test_install_requires_app_header(manager):
    app = FastAPI()
    app.state.components = manager
    app.include_router(router)
    client = TestClient(app)

    assert client.post(f"/components/{GPU.id}/install").status_code == 403
    assert client.delete(f"/components/{GPU.id}").status_code == 403
    assert client.post("/components/unknown/install", headers=HEADERS).status_code == 404
    assert client.get("/components").json()["supported"] is True


def test_unsupported_outside_bundled_python(tmp_path, monkeypatch):
    monkeypatch.delenv("ECHOSUB_BUNDLED_PYTHON", raising=False)
    with pytest.raises(ComponentError, match="不支援"):
        ComponentManager(tmp_path).start_install(GPU)
