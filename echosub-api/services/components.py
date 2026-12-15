"""選用元件（Whisper GPU 加速、離線翻譯）的下載、安裝與移除。

只在桌面版內建的 Python 中啟用：元件放在使用者的本機資料目錄，更新 EchoSub 時不會被清掉。
安裝先寫入暫存資料夾，完成後才改名，因此取消或失敗不會留下不完整的元件。
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import logging
import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from services.capabilities import nvidia_gpu_present, whisper_gpu_available

logger = logging.getLogger(__name__)

LOCK_DIR = Path(__file__).resolve().parent.parent / "components"
STAMP_NAME = ".echosub-component"
REMOVE_NAME = ".echosub-remove"
MB = 1024 * 1024

ComponentState = Literal["not_installed", "outdated", "installing", "installed", "removing"]


@dataclass(frozen=True)
class ComponentSpec:
    id: str
    download_mb: int
    installed_mb: int
    pip_args: tuple[str, ...] = ()

    @property
    def lock_file(self) -> Path:
        return LOCK_DIR / f"{self.id}.lock"

    @property
    def required_free_mb(self) -> int:
        # 安裝途中下載檔與解壓後的檔案會同時存在
        return self.download_mb + self.installed_mb + 500

    def stamp(self) -> str:
        text = self.lock_file.read_text(encoding="utf-8")
        return hashlib.sha256(text.encode("utf-8")).hexdigest()


# 大小為實測值，更新鎖定檔的主要套件時需一併更新
COMPONENTS = {
    spec.id: spec
    for spec in (
        ComponentSpec("whisper-gpu", download_mb=527, installed_mb=740),
        ComponentSpec(
            "local-model",
            download_mb=2750,
            installed_mb=4400,
            pip_args=("--extra-index-url", "https://download.pytorch.org/whl/cu128"),
        ),
    )
}


class ComponentError(Exception):
    """可直接顯示給使用者的錯誤。"""


def components_supported() -> bool:
    """只有桌面版內建的 Python 才由 EchoSub 管理元件，不更動使用者自己的 Python 環境。"""
    return sys.platform == "win32" and os.environ.get("ECHOSUB_BUNDLED_PYTHON") == "1"


def default_components_dir() -> Path:
    """數 GB 的檔案放 %LOCALAPPDATA%，不放會隨帳號漫遊的 %APPDATA%。"""
    override = os.environ.get("ECHOSUB_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser() / "components"
    local = os.environ.get("LOCALAPPDATA", "").strip()
    base = Path(local) if local else Path.home() / "AppData" / "Local"
    return base / "EchoSub" / "components"


class ComponentManager:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or default_components_dir()
        self._task: asyncio.Task | None = None
        self._active_id: str | None = None
        self._progress = 0
        self._message = ""
        self._errors: dict[str, str] = {}

    def _dir(self, spec: ComponentSpec) -> Path:
        return self.root / spec.id

    def _temp_dir(self, spec: ComponentSpec) -> Path:
        return self.root / f"{spec.id}.tmp"

    def state(self, spec: ComponentSpec) -> ComponentState:
        if self._active_id == spec.id:
            return "installing"
        target = self._dir(spec)
        if (target / REMOVE_NAME).is_file():
            return "removing"
        try:
            installed = (target / STAMP_NAME).read_text(encoding="utf-8").strip()
        except OSError:
            return "not_installed"
        return "installed" if installed == spec.stamp() else "outdated"

    def startup(self) -> None:
        """清掉上次未完成或待移除的資料夾，並啟用已安裝的元件。須在載入 torch 等套件前呼叫。"""
        if not components_supported():
            return
        for spec in COMPONENTS.values():
            shutil.rmtree(self._temp_dir(spec), ignore_errors=True)
            if self.state(spec) == "removing":
                self._delete(spec)
            elif self.state(spec) == "installed":
                self._activate(spec)

    def _delete(self, spec: ComponentSpec) -> None:
        """先改名再刪除，避免刪到一半時留下看似完整的元件。"""
        target = self._dir(spec)
        if not target.exists():
            return
        trash = self._temp_dir(spec)
        shutil.rmtree(trash, ignore_errors=True)
        target.rename(trash)
        shutil.rmtree(trash, ignore_errors=True)

    def _activate(self, spec: ComponentSpec) -> None:
        path = str(self._dir(spec))
        if path not in sys.path:
            # 放在最後，核心套件永遠以內建版本優先
            sys.path.append(path)
        importlib.invalidate_caches()
        whisper_gpu_available.cache_clear()

    def snapshot(self) -> dict:
        supported = components_supported()
        items = []
        for spec in COMPONENTS.values():
            state = self.state(spec)
            installing = state == "installing"
            items.append(
                {
                    "id": spec.id,
                    "state": state,
                    "download_mb": spec.download_mb,
                    "installed_mb": spec.installed_mb,
                    "progress": self._progress if installing else None,
                    "message": self._message if installing else None,
                    "error": self._errors.get(spec.id),
                }
            )
        return {
            "supported": supported,
            "gpu_present": supported and nvidia_gpu_present(),
            "components": items,
        }

    def start_install(self, spec: ComponentSpec) -> None:
        if not components_supported():
            raise ComponentError("目前的執行方式不支援由 EchoSub 安裝元件")
        if self._active_id is not None:
            raise ComponentError("已有元件正在安裝，請等待完成")
        state = self.state(spec)
        if state == "installed":
            return
        if state == "removing":
            raise ComponentError("此元件等待移除中，請重新啟動 EchoSub 後再安裝")
        self.root.mkdir(parents=True, exist_ok=True)
        free_mb = shutil.disk_usage(self.root).free // MB
        if free_mb < spec.required_free_mb:
            raise ComponentError(
                f"磁碟空間不足：安裝過程需要約 {spec.required_free_mb / 1024:.1f} GB，"
                f"目前剩餘 {free_mb / 1024:.1f} GB"
            )
        self._errors.pop(spec.id, None)
        self._active_id = spec.id
        self._progress = 0
        self._message = "正在準備下載..."
        self._task = asyncio.create_task(
            self._install(spec), name=f"component-install-{spec.id}"
        )

    async def cancel_install(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    def remove(self, spec: ComponentSpec) -> None:
        """執行中的 DLL 無法刪除，因此只做標記，下次啟動時才真正移除。"""
        if self._active_id == spec.id:
            raise ComponentError("元件正在安裝，請先取消")
        target = self._dir(spec)
        if target.is_dir():
            (target / REMOVE_NAME).touch()

    def _command(self, spec: ComponentSpec, target: Path) -> list[str]:
        return [
            sys.executable, "-m", "pip", "install",
            "--target", str(target),
            "--no-deps", "--require-hashes", "--only-binary", ":all:",
            "--no-cache-dir", "--no-input", "--disable-pip-version-check",
            "--isolated", "--progress-bar", "raw",
            *spec.pip_args,
            "-r", str(spec.lock_file),
        ]  # fmt: skip

    async def _install(self, spec: ComponentSpec) -> None:
        temp = self._temp_dir(spec)
        try:
            await asyncio.to_thread(shutil.rmtree, temp, True)
            target = temp / "packages"
            work = temp / "work"
            work.mkdir(parents=True)
            await self._run_pip(spec, self._command(spec, target), work)
            (target / STAMP_NAME).write_text(spec.stamp(), encoding="utf-8")
            await asyncio.to_thread(self._publish, spec, target)
            self._activate(spec)
            logger.info("已安裝選用元件: %s", spec.id)
        except asyncio.CancelledError:
            logger.info("已取消安裝選用元件: %s", spec.id)
            raise
        except ComponentError as exc:
            self._errors[spec.id] = str(exc)
        except Exception as exc:
            logger.exception("安裝選用元件失敗: %s", spec.id)
            self._errors[spec.id] = f"安裝失敗：{exc}"
        finally:
            await asyncio.to_thread(shutil.rmtree, temp, True)
            self._active_id = None

    def _publish(self, spec: ComponentSpec, target: Path) -> None:
        final = self._dir(spec)
        if final.exists():
            # 版本過期的舊元件沒有被載入，可以直接刪除
            shutil.rmtree(final)
        target.rename(final)

    async def _run_pip(self, spec: ComponentSpec, command: list[str], work: Path) -> None:
        env = {**os.environ, "TEMP": str(work), "TMP": str(work), "PYTHONNOUSERSITE": "1"}
        proc = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=env,
        )
        tail: list[str] = []
        tracker = DownloadTracker(spec.download_mb * MB)
        try:
            assert proc.stdout is not None
            async for raw in proc.stdout:
                line = raw.decode("utf-8", "replace").strip()
                if tracker.feed(line):
                    self._progress = tracker.percent
                    self._message = f"正在下載（{tracker.done // MB} / {spec.download_mb} MB）"
                elif line.startswith("Installing collected packages"):
                    self._progress = 99
                    self._message = "正在解壓縮與安裝，可能需要幾分鐘..."
                elif line:
                    tail = [*tail[-19:], line]
            code = await proc.wait()
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        if code != 0:
            logger.error("pip 安裝 %s 失敗（代碼 %s）:\n%s", spec.id, code, "\n".join(tail))
            raise ComponentError("下載或安裝失敗，請檢查網路連線後重試（詳細原因見 backend.log）")


class DownloadTracker:
    """累計 pip --progress-bar raw 輸出的「Progress 已下載 of 總量」（每個套件各自從 0 計）。"""

    _PATTERN = re.compile(r"^Progress (\d+) of (\d+)$")

    def __init__(self, expected_total: int) -> None:
        self._expected = max(1, expected_total)
        self._finished = 0
        self._current = 0

    def feed(self, line: str) -> bool:
        match = self._PATTERN.match(line)
        if not match:
            return False
        current = int(match.group(1))
        if current < self._current:
            self._finished += self._current
        self._current = current
        return True

    @property
    def done(self) -> int:
        return self._finished + self._current

    @property
    def percent(self) -> int:
        return min(98, self.done * 100 // self._expected)
