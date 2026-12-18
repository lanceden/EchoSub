#!/usr/bin/env python3
"""EchoSub 代理技能共用執行腳本（僅使用 Python 標準庫）。

支援四個子命令：
- locate：四層定位本機 EchoSub（探測執行中後端 → install.json/skill.json → 掃描常見位置）
- run：路線 A，透過 EchoSub 後端（本地模型或雲端 API）串流翻譯並產出雙語 SRT
- extract：路線 B 第一步，鎖定時間軸並輸出純文字批次 JSON（無 EchoSub 時可對 SRT/VTT 降級處理）
- merge：路線 B 第二步，嚴格驗證代理譯文索引一一對應後合回雙語 SRT
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import mimetypes
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

SKILL_VERSION = "0.11.0"
RELEASES_URL = "https://github.com/lanceden/EchoSub/releases"
RELEASES_API_URL = "https://api.github.com/repos/lanceden/EchoSub/releases/latest"
BACKEND_HOST = "127.0.0.1"
MANAGED_PORTS = (41736, 41737, 41738, 41739, 41740)
PROBE_PORTS = (*MANAGED_PORTS, 8000)
SUBTITLE_EXTENSIONS = {".srt", ".vtt"}
MEDIA_EXTENSIONS = {
    ".mp4",
    ".webm",
    ".mkv",
    ".mov",
    ".m4v",
    ".avi",
    ".mp3",
    ".wav",
    ".m4a",
    ".flac",
    ".ogg",
    ".aac",
}
UPDATE_CHECK_INTERVAL_SECONDS = 24 * 60 * 60
NO_ECHOSUB_NOTICE = (
    "此模式未經過 EchoSub 的字幕整理與術語表管線，翻譯品質與風格將直接取決於目前對話代理的表現；"
    f"若需語音轉錄、完整字幕管線或歷史紀錄管理，可安裝 EchoSub：{RELEASES_URL}"
)


@dataclass(frozen=True)
class InstallInfo:
    exe_path: str | None
    api_dir: str
    python_path: str
    version: str | None
    source: str


def resolve_data_dir() -> Path:
    override = (os.environ.get("ECHOSUB_DATA_DIR") or "").strip()
    if override:
        return Path(override)
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / "EchoSub"
        return Path.home() / "AppData" / "Roaming" / "EchoSub"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "EchoSub"
    xdg = (os.environ.get("XDG_DATA_HOME") or "").strip()
    return (Path(xdg) if xdg else Path.home() / ".local" / "share") / "echosub"


def _http_get_json(url: str, timeout: float = 1.5) -> dict | None:
    req = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": f"EchoSub-Skill/{SKILL_VERSION}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            data = json.loads(resp.read().decode("utf-8"))
            return data if isinstance(data, dict) else None
    except Exception:
        return None


def probe_running_backend(
    ports: tuple[int, ...] | None = None,
    timeout: float = 0.8,
) -> str | None:
    target_ports = PROBE_PORTS if ports is None else ports
    for port in target_ports:
        base = f"http://{BACKEND_HOST}:{port}"
        data = _http_get_json(f"{base}/health", timeout=timeout)
        if data and data.get("app") == "echosub":
            return base
    return None


def _validate_install_record(data: dict, source: str) -> InstallInfo | None:
    api_dir = str(data.get("apiDir") or "").strip()
    python_path = str(data.get("pythonPath") or "").strip()
    exe_path = str(data.get("exePath") or "").strip() or None
    version = str(data.get("version") or "").strip() or None
    if not api_dir or not python_path:
        return None
    if not Path(api_dir).is_dir() or not Path(python_path).is_file():
        return None
    return InstallInfo(
        exe_path=exe_path,
        api_dir=api_dir,
        python_path=python_path,
        version=version,
        source=source,
    )


def _install_from_folder(folder: Path, source: str) -> InstallInfo | None:
    folder = folder.expanduser()
    if folder.is_file() and folder.name.lower() == "echosub.exe":
        folder = folder.parent
    exe = folder / "EchoSub.exe"
    api_dir = folder / "resources" / "echosub-api"
    py = folder / "resources" / "python" / "python.exe"
    if api_dir.is_dir() and py.is_file():
        return InstallInfo(
            exe_path=str(exe) if exe.is_file() else None,
            api_dir=str(api_dir),
            python_path=str(py),
            version=None,
            source=source,
        )
    return None


def _default_scan_roots() -> list[Path]:
    home = Path.home()
    roots = [
        home / "Downloads",
        home / "Desktop",
        home / "Documents",
        home / "Apps",
    ]
    if sys.platform == "win32":
        for drive in ("C:", "D:"):
            roots.extend([Path(f"{drive}/Tools"), Path(f"{drive}/Apps"), Path(f"{drive}/EchoSub")])
    return roots


def find_echosub_install(
    *,
    data_dir: Path | None = None,
    scan_roots: list[Path] | None = None,
) -> InstallInfo | None:
    ddir = data_dir or resolve_data_dir()

    # 優先讀使用者手動指定（第 4 層記憶）與桌面版自動寫入（第 2 層）
    for filename, source in (("skill.json", "skill.json"), ("install.json", "install.json")):
        path = ddir / filename
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(data, dict):
            info = _validate_install_record(data, source)
            if info is not None:
                return info

    # 第 3 層：非遞迴掃描常見位置的 EchoSub*\EchoSub.exe
    roots = scan_roots if scan_roots is not None else _default_scan_roots()
    for root in roots:
        if not root.is_dir():
            continue
        direct = _install_from_folder(root, "scan")
        if direct is not None:
            return direct
        try:
            children = list(root.iterdir())
        except OSError:
            continue
        for child in children:
            if not child.is_dir():
                continue
            if not child.name.lower().startswith("echosub"):
                continue
            found = _install_from_folder(child, "scan")
            if found is not None:
                return found

    return None


def save_skill_install_path(folder_or_exe: str, data_dir: Path | None = None) -> InstallInfo:
    info = _install_from_folder(Path(folder_or_exe), "skill.json")
    if info is None:
        raise ValueError(
            f"在「{folder_or_exe}」找不到有效的 EchoSub 內建後端（需包含 resources/echosub-api 與 resources/python/python.exe）"
        )
    ddir = data_dir or resolve_data_dir()
    ddir.mkdir(parents=True, exist_ok=True)
    target = ddir / "skill.json"
    tmp = ddir / f"skill.{os.getpid()}.tmp"
    payload = {
        "exePath": info.exe_path,
        "apiDir": info.api_dir,
        "pythonPath": info.python_path,
        "updatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(target)
    return info


def _parse_semver(ver: str | None) -> tuple[int, ...] | None:
    if not ver:
        return None
    cleaned = ver.strip().lstrip("vV")
    match = re.match(r"^(\d+(?:\.\d+)*)", cleaned)
    if not match:
        return None
    return tuple(int(part) for part in match.group(1).split("."))


def _is_newer_version(candidate: str | None, current: str = SKILL_VERSION) -> bool:
    c = _parse_semver(candidate)
    cur = _parse_semver(current)
    if c is None or cur is None:
        return False
    width = max(len(c), len(cur))
    c_pad = c + (0,) * (width - len(c))
    cur_pad = cur + (0,) * (width - len(cur))
    return c_pad > cur_pad


def check_for_skill_update(
    *,
    install_version: str | None = None,
    data_dir: Path | None = None,
    online: bool = True,
    releases_api_url: str = RELEASES_API_URL,
    timeout: float = 1.5,
    now: float | None = None,
) -> str | None:
    if os.environ.get("ECHOSUB_NO_UPDATE_CHECK") == "1":
        return None

    # 1. 零網路本地比對：桌面版 install.json 版號
    if install_version and _is_newer_version(install_version, SKILL_VERSION):
        return (
            f"提示：本機 EchoSub 桌面版已更新至 v{install_version}，但目前技能為 v{SKILL_VERSION}。"
            "可開啟 EchoSub 設定頁「代理技能」一鍵同步更新。"
        )

    if not online:
        return None

    # 2. 低頻線上檢查（每 24 小時最多一次）
    ddir = data_dir or resolve_data_dir()
    cache_path = ddir / "skill-update-check.json"
    current_ts = time.time() if now is None else now
    latest_version: str | None = None

    if cache_path.is_file():
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
            checked_at = float(cache.get("checkedAt", 0))
            if current_ts - checked_at < UPDATE_CHECK_INTERVAL_SECONDS:
                latest_version = str(cache.get("latestVersion") or "").strip() or None
            else:
                latest_version = None
        except Exception:
            latest_version = None
    else:
        cache = None

    need_fetch = True
    if cache_path.is_file():
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
            if current_ts - float(cache.get("checkedAt", 0)) < UPDATE_CHECK_INTERVAL_SECONDS:
                need_fetch = False
        except Exception:
            need_fetch = True

    if need_fetch:
        data = _http_get_json(releases_api_url, timeout=timeout)
        if data and data.get("tag_name"):
            latest_version = str(data["tag_name"]).strip().lstrip("vV")
            try:
                ddir.mkdir(parents=True, exist_ok=True)
                cache_path.write_text(
                    json.dumps(
                        {"checkedAt": current_ts, "latestVersion": latest_version},
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
            except OSError:
                pass

    if latest_version and _is_newer_version(latest_version, SKILL_VERSION):
        return (
            f"提示：EchoSub 技能有新版 v{latest_version}（目前 v{SKILL_VERSION}），"
            f"可透過 EchoSub 設定頁一鍵同步或前往 {RELEASES_URL} 更新。"
        )
    return None


def _is_port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((BACKEND_HOST, port))
            return True
        except OSError:
            return False


class ManagedBackend:
    """找到執行中的 EchoSub 後端，或在必要時啟動內建 uvicorn 並於離開時關閉。"""

    def __init__(
        self,
        *,
        data_dir: Path | None = None,
        scan_roots: list[Path] | None = None,
        probe_ports: tuple[int, ...] | None = None,
        managed_ports: tuple[int, ...] | None = None,
        startup_timeout: float = 25.0,
    ) -> None:
        self.data_dir = data_dir or resolve_data_dir()
        self.scan_roots = scan_roots
        self.probe_ports = PROBE_PORTS if probe_ports is None else probe_ports
        self.managed_ports = MANAGED_PORTS if managed_ports is None else managed_ports
        self.startup_timeout = startup_timeout
        self.base_url: str | None = None
        self.install_info: InstallInfo | None = None
        self.process: subprocess.Popen | None = None
        self._log_file = None

    def __enter__(self) -> ManagedBackend:
        self.install_info = find_echosub_install(
            data_dir=self.data_dir, scan_roots=self.scan_roots
        )
        running = probe_running_backend(ports=self.probe_ports)
        if running:
            self.base_url = running
            return self

        if self.install_info is None:
            return self

        port = next((p for p in self.managed_ports if _is_port_free(p)), None)
        if port is None:
            raise RuntimeError(
                f"找不到可用埠（{self.managed_ports[0]}–{self.managed_ports[-1]} 皆被佔用）。"
            )

        env = dict(os.environ)
        env.pop("PYTHONHOME", None)
        env.pop("PYTHONPATH", None)
        env["PYTHONNOUSERSITE"] = "1"
        env["ECHOSUB_BUNDLED_PYTHON"] = "1"

        self.data_dir.mkdir(parents=True, exist_ok=True)
        log_path = self.data_dir / "backend.log"
        self._log_file = open(log_path, "ab")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.process = subprocess.Popen(
            [
                self.install_info.python_path,
                "-m",
                "uvicorn",
                "main:app",
                "--host",
                BACKEND_HOST,
                "--port",
                str(port),
            ],
            cwd=self.install_info.api_dir,
            env=env,
            stdout=self._log_file,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )

        deadline = time.monotonic() + self.startup_timeout
        base = f"http://{BACKEND_HOST}:{port}"
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError(
                    f"EchoSub 後端啟動失敗（結束碼 {self.process.returncode}），請查看日誌：{log_path}"
                )
            data = _http_get_json(f"{base}/health", timeout=0.8)
            if data and data.get("app") == "echosub":
                self.base_url = base
                return self
            time.sleep(0.35)

        self.close()
        raise RuntimeError(f"EchoSub 後端啟動逾時，請查看日誌：{log_path}")

    def close(self) -> None:
        if self.process is not None:
            try:
                self.process.terminate()
                self.process.wait(timeout=5)
            except Exception:
                try:
                    self.process.kill()
                except Exception:
                    pass
            self.process = None
        if self._log_file is not None:
            try:
                self._log_file.close()
            except Exception:
                pass
            self._log_file = None

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


def _is_url(value: str) -> bool:
    return bool(re.match(r"^https?://", value.strip(), re.IGNORECASE))


def find_sibling_subtitle(media_path: Path) -> Path | None:
    if not media_path.is_file():
        return None
    stem = media_path.stem
    parent = media_path.parent
    for suffix in (".srt", ".en.srt", ".vtt", ".en.vtt"):
        candidate = parent / f"{stem}{suffix}"
        if candidate.is_file():
            return candidate
    return None


def _normalize_timestamp(ts: str) -> str:
    cleaned = ts.strip().replace(".", ",")
    parts = cleaned.split(":")
    if len(parts) == 2:
        cleaned = f"00:{cleaned}"
    match = re.match(r"^(\d{1,2}):(\d{2}):(\d{2}),(\d{1,3})$", cleaned)
    if not match:
        return cleaned
    h, m, s, ms = match.groups()
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{ms.ljust(3, '0')[:3]}"


def parse_srt_or_vtt(content: str) -> list[dict[str, object]]:
    text = content.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    entries: list[dict[str, object]] = []
    i = 0
    total = len(lines)
    while i < total:
        line = lines[i].strip()
        if not line or line.upper().startswith(("WEBVTT", "NOTE", "STYLE", "REGION")):
            i += 1
            continue
        if "-->" not in line and i + 1 < total and "-->" in lines[i + 1]:
            i += 1
            line = lines[i].strip()
        if "-->" not in line:
            i += 1
            continue
        left, right = line.split("-->", 1)
        start = _normalize_timestamp(left.strip())
        end = _normalize_timestamp(right.strip().split()[0])
        i += 1
        body_lines: list[str] = []
        while i < total and lines[i].strip() != "":
            body_lines.append(lines[i].strip())
            i += 1
        cue_text = "\n".join(body_lines).strip()
        if cue_text:
            entries.append(
                {
                    "index": len(entries) + 1,
                    "start": start,
                    "end": end,
                    "text": cue_text,
                }
            )
    return entries


def build_bilingual_srt(cues: list[dict[str, object]]) -> str:
    blocks: list[str] = []
    for idx, cue in enumerate(cues, start=1):
        start = str(cue.get("start") or "00:00:00,000")
        end = str(cue.get("end") or "00:00:00,000")
        zh = str(cue.get("zh") or "").strip()
        en = str(cue.get("en") or cue.get("text") or "").strip()
        text_lines = [line for line in (zh, en) if line]
        blocks.append(f"{idx}\n{start} --> {end}\n" + "\n".join(text_lines))
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def _sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name).strip(" .")
    return cleaned[:100] or "echosub_output"


def default_output_path(input_value: str, title: str | None = None) -> Path:
    if not _is_url(input_value):
        src = Path(input_value).expanduser()
        return src.with_name(f"{src.stem}.bilingual.srt")
    base = _sanitize_filename(title or urllib.parse.urlparse(input_value).netloc or "echosub")
    return Path.cwd() / f"{base}.bilingual.srt"


def choose_non_clobber_path(desired: Path) -> Path:
    target = desired
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        probe = target.parent / f".echosub_write_test_{os.getpid()}"
        probe.write_text("", encoding="utf-8")
        probe.unlink(missing_ok=True)
    except OSError:
        fallback_dir = Path.home() / "EchoSub-output"
        fallback_dir.mkdir(parents=True, exist_ok=True)
        target = fallback_dir / desired.name

    if not target.exists():
        return target
    stem = target.stem
    suffix = target.suffix
    counter = 1
    while True:
        candidate = target.with_name(f"{stem} ({counter}){suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


def _build_multipart_body(
    field_name: str, filename: str, content: bytes, content_type: str | None = None
) -> tuple[bytes, str]:
    boundary = f"----EchoSubSkill{uuid.uuid4().hex}"
    ctype = content_type or mimetypes.guess_type(filename)[0] or "application/octet-stream"
    parts = [
        f"--{boundary}\r\n".encode("utf-8"),
        f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'.encode(
            "utf-8"
        ),
        f"Content-Type: {ctype}\r\n\r\n".encode("utf-8"),
        content,
        f"\r\n--{boundary}--\r\n".encode("utf-8"),
    ]
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _http_post_json(url: str, payload: dict, timeout: float = 600.0) -> dict:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"後端回傳錯誤 HTTP {exc.code}：{detail}") from exc


def _http_post_file_json(url: str, file_path: Path, timeout: float = 300.0) -> dict:
    body, content_type = _build_multipart_body(
        "file", file_path.name, file_path.read_bytes(), "text/plain; charset=utf-8"
    )
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Content-Type": content_type, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"後端回傳錯誤 HTTP {exc.code}：{detail}") from exc


def _open_ndjson_stream(
    base_url: str,
    *,
    input_value: str,
    quality_mode: str,
    source_lang: str | None,
    target_lang: str | None,
):
    if _is_url(input_value):
        payload: dict[str, object] = {
            "url": input_value.strip(),
            "quality_mode": quality_mode,
        }
        if source_lang:
            payload["source_lang"] = source_lang
        if target_lang:
            payload["target_lang"] = target_lang
        req = urllib.request.Request(
            f"{base_url}/url/translate_stream",
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        return urllib.request.urlopen(req, timeout=3600)

    local_path = Path(input_value).expanduser().resolve()
    if not local_path.is_file():
        raise FileNotFoundError(f"找不到檔案：{input_value}")

    if local_path.suffix.lower() in SUBTITLE_EXTENSIONS:
        params: dict[str, str] = {"quality_mode": quality_mode}
        if source_lang:
            params["source_lang"] = source_lang
        if target_lang:
            params["target_lang"] = target_lang
        query = urllib.parse.urlencode(params)
        body, content_type = _build_multipart_body(
            "file", local_path.name, local_path.read_bytes(), "text/plain; charset=utf-8"
        )
        req = urllib.request.Request(
            f"{base_url}/jobs/srt?{query}",
            data=body,
            method="POST",
            headers={"Content-Type": content_type},
        )
        return urllib.request.urlopen(req, timeout=3600)

    payload = {
        "file_path": str(local_path),
        "quality_mode": quality_mode,
    }
    if source_lang:
        payload["source_lang"] = source_lang
    if target_lang:
        payload["target_lang"] = target_lang
    req = urllib.request.Request(
        f"{base_url}/media/transcribe_path_stream",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    return urllib.request.urlopen(req, timeout=3600)


def cmd_locate(args: argparse.Namespace) -> int:
    data_dir = resolve_data_dir()
    if args.save_path:
        try:
            info = save_skill_install_path(args.save_path, data_dir=data_dir)
        except ValueError as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
            return 1
        print(
            json.dumps(
                {
                    "ok": True,
                    "found": True,
                    "source": info.source,
                    "exePath": info.exe_path,
                    "apiDir": info.api_dir,
                    "pythonPath": info.python_path,
                    "version": info.version,
                },
                ensure_ascii=False,
            )
        )
        return 0

    running = probe_running_backend()
    info = find_echosub_install(data_dir=data_dir)
    configured: bool | None = None
    backend_name: str | None = None
    if running:
        settings = _http_get_json(f"{running}/settings", timeout=2.0)
        if settings:
            configured = bool(settings.get("configured"))
            backend_name = str(settings.get("translator_backend") or "")

    payload = {
        "ok": True,
        "found": bool(running or info),
        "runningBackend": running,
        "configured": configured,
        "translatorBackend": backend_name,
        "install": (
            {
                "source": info.source,
                "exePath": info.exe_path,
                "apiDir": info.api_dir,
                "pythonPath": info.python_path,
                "version": info.version,
            }
            if info
            else None
        ),
        "skillVersion": SKILL_VERSION,
        "releasesUrl": RELEASES_URL,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    started = time.monotonic()
    data_dir = resolve_data_dir()
    with ManagedBackend(data_dir=data_dir) as backend:
        if not backend.base_url:
            print(
                f"找不到 EchoSub。請先至 {RELEASES_URL} 下載安裝，"
                "或對現有 SRT/VTT 改用 extract --allow-no-echosub 由代理直接翻譯。",
                file=sys.stderr,
            )
            return 2

        settings = _http_get_json(f"{backend.base_url}/settings", timeout=5.0) or {}
        if not settings.get("configured"):
            print(
                "EchoSub 尚未完成翻譯引擎設定。請先開啟 EchoSub 設定本地模型或雲端 API，"
                "或改用代理直翻路線（extract / merge）。",
                file=sys.stderr,
            )
            return 3

        effective_quality = args.quality
        if args.quality == "high" and settings.get("supports_high_quality_batch") is False:
            print(
                "[提示] 目前設定的翻譯引擎不支援高品質批次模式，後端將自動以快速模式處理。",
                flush=True,
            )
            effective_quality = "fast"

        cues_by_index: dict[int, dict[str, object]] = {}
        title: str | None = None
        last_status_ts = 0.0
        total_hint: int | None = None

        try:
            with _open_ndjson_stream(
                backend.base_url,
                input_value=args.input,
                quality_mode=args.quality,
                source_lang=args.source_lang,
                target_lang=args.target_lang,
            ) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    etype = event.get("type")
                    if etype == "status":
                        if event.get("title"):
                            title = str(event["title"])
                        if event.get("total"):
                            total_hint = int(event["total"])
                        now = time.monotonic()
                        if now - last_status_ts >= 2.0 or event.get("stage") in {
                            "fetching",
                            "downloading",
                            "whisper",
                            "translating",
                        }:
                            msg = str(event.get("message") or "").strip()
                            if msg:
                                print(f"[進度] {msg}", flush=True)
                                last_status_ts = now
                    elif etype == "cue":
                        idx = int(event.get("index", len(cues_by_index) + 1))
                        cues_by_index[idx] = {
                            "index": idx,
                            "start": event.get("start", ""),
                            "end": event.get("end", ""),
                            "en": event.get("en", ""),
                            "zh": event.get("zh", ""),
                        }
                    elif etype == "error":
                        msg = str(event.get("message") or "後端發生未知錯誤")
                        print(f"[錯誤] {msg}", file=sys.stderr)
                        return 1
                    elif etype == "cancelled":
                        done_count = len(cues_by_index)
                        total_str = f" / {total_hint}" if total_hint else ""
                        print(
                            f"[已取消] 已翻譯 {done_count}{total_str} 句；重跑同一輸入可由後端續譯。",
                            file=sys.stderr,
                        )
                        return 4
                    elif etype == "done":
                        if event.get("title"):
                            title = str(event["title"])
                        break
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            print(f"[錯誤] 後端 HTTP {exc.code}：{detail}", file=sys.stderr)
            return 1

        ordered = [cues_by_index[k] for k in sorted(cues_by_index)]
        if not ordered:
            print("[錯誤] 未收到任何翻譯字幕。", file=sys.stderr)
            return 1

        desired = Path(args.out).expanduser() if args.out else default_output_path(args.input, title)
        out_path = choose_non_clobber_path(desired)
        out_path.write_text(build_bilingual_srt(ordered), encoding="utf-8")

        elapsed = round(time.monotonic() - started, 1)
        install_ver = backend.install_info.version if backend.install_info else None
        update_msg = (
            None
            if args.no_update_check
            else check_for_skill_update(install_version=install_ver, data_dir=data_dir)
        )
        summary = {
            "ok": True,
            "outputPath": str(out_path),
            "count": len(ordered),
            "elapsedSeconds": elapsed,
            "qualityMode": effective_quality,
            "translatorSource": f"backend:{settings.get('translator_backend', 'unknown')}",
            "updateNotice": update_msg,
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        if update_msg:
            print(update_msg)
        return 0


def cmd_extract(args: argparse.Namespace) -> int:
    data_dir = resolve_data_dir()
    work_dir = (
        Path(args.work_dir).expanduser().resolve()
        if args.work_dir
        else Path(tempfile.mkdtemp(prefix="echosub_agent_"))
    )
    work_dir.mkdir(parents=True, exist_ok=True)
    batches_dir = work_dir / "batches"
    batches_dir.mkdir(parents=True, exist_ok=True)

    title: str | None = None
    source_lang: str = args.source_lang or "en"
    is_asr = False
    entries: list[dict[str, object]] = []
    mode = "echosub-backend"
    notice: str | None = None

    with ManagedBackend(data_dir=data_dir) as backend:
        if backend.base_url:
            if _is_url(args.input):
                payload = {"url": args.input.strip()}
                if args.source_lang:
                    payload["source_lang"] = args.source_lang
                res = _http_post_json(f"{backend.base_url}/extract/url", payload)
            else:
                local_path = Path(args.input).expanduser().resolve()
                if not local_path.is_file():
                    print(f"[錯誤] 找不到檔案：{args.input}", file=sys.stderr)
                    return 1
                if local_path.suffix.lower() in SUBTITLE_EXTENSIONS:
                    query = (
                        f"?{urllib.parse.urlencode({'source_lang': args.source_lang})}"
                        if args.source_lang
                        else ""
                    )
                    res = _http_post_file_json(f"{backend.base_url}/extract/srt{query}", local_path)
                else:
                    payload = {"file_path": str(local_path)}
                    if args.source_lang:
                        payload["source_lang"] = args.source_lang
                    res = _http_post_json(f"{backend.base_url}/extract/media_path", payload)
            title = str(res.get("title") or "")
            source_lang = str(res.get("source_lang") or source_lang)
            is_asr = bool(res.get("is_asr"))
            entries = list(res.get("entries") or [])
        else:
            if not args.allow_no_echosub:
                print(f"找不到 EchoSub。請至 {RELEASES_URL} 下載安裝。", file=sys.stderr)
                return 2
            if _is_url(args.input):
                print(
                    f"找不到 EchoSub，無法處理網址。請至 {RELEASES_URL} 下載安裝。",
                    file=sys.stderr,
                )
                return 2
            local_path = Path(args.input).expanduser().resolve()
            if not local_path.is_file():
                print(f"[錯誤] 找不到檔案：{args.input}", file=sys.stderr)
                return 1
            sub_path: Path | None = None
            if local_path.suffix.lower() in SUBTITLE_EXTENSIONS:
                sub_path = local_path
            elif local_path.suffix.lower() in MEDIA_EXTENSIONS:
                sub_path = find_sibling_subtitle(local_path)
            if sub_path is None:
                print(
                    f"找不到 EchoSub，且影片旁沒有現成 SRT/VTT 字幕檔。請至 {RELEASES_URL} 下載安裝 EchoSub 以進行語音轉錄。",
                    file=sys.stderr,
                )
                return 2
            raw_text = sub_path.read_text(encoding="utf-8-sig")
            entries = parse_srt_or_vtt(raw_text)
            title = sub_path.stem
            mode = "no-echosub-direct"
            notice = NO_ECHOSUB_NOTICE

    if not entries:
        print("[錯誤] 未能提取任何字幕條目。", file=sys.stderr)
        return 1

    timeline_path = work_dir / "timeline.json"
    timeline_payload = {
        "input": args.input,
        "title": title,
        "source_lang": source_lang,
        "is_asr": is_asr,
        "mode": mode,
        "entries": entries,
    }
    timeline_path.write_text(
        json.dumps(timeline_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    batch_size = max(1, int(args.batch_size))
    batch_files: list[str] = []
    for offset in range(0, len(entries), batch_size):
        chunk = entries[offset : offset + batch_size]
        # 嚴格只輸出 index 與 text，不含時間戳，防止代理誤改時間軸
        stripped = [{"index": item["index"], "text": item["text"]} for item in chunk]
        batch_num = len(batch_files) + 1
        batch_file = batches_dir / f"batch_{batch_num:03d}.json"
        batch_file.write_text(json.dumps(stripped, ensure_ascii=False, indent=2), encoding="utf-8")
        batch_files.append(str(batch_file))

    result = {
        "ok": True,
        "mode": mode,
        "notice": notice,
        "title": title,
        "sourceLang": source_lang,
        "isAsr": is_asr,
        "count": len(entries),
        "timelinePath": str(timeline_path),
        "batchFiles": batch_files,
        "defaultOut": str(default_output_path(args.input, title)),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _load_translations(paths: list[str]) -> dict[int, str]:
    files: list[Path] = []
    for raw in paths:
        p = Path(raw).expanduser()
        if p.is_dir():
            files.extend(sorted(p.glob("*.json")))
        elif p.is_file():
            files.append(p)
        else:
            raise FileNotFoundError(f"找不到譯文檔或資料夾：{raw}")

    mapping: dict[int, str] = {}
    for file_path in files:
        data = json.loads(file_path.read_text(encoding="utf-8-sig"))
        if isinstance(data, list):
            for item in data:
                if not isinstance(item, dict) or "index" not in item:
                    raise ValueError(f"{file_path.name} 包含格式錯誤的項目（缺少 index）")
                idx = int(item["index"])
                zh = str(item.get("zh") or item.get("translation") or "").strip()
                mapping[idx] = zh
        elif isinstance(data, dict):
            for key, val in data.items():
                mapping[int(key)] = str(val or "").strip()
        else:
            raise ValueError(f"{file_path.name} 必須是 JSON 陣列或物件")
    return mapping


def cmd_merge(args: argparse.Namespace) -> int:
    data_dir = resolve_data_dir()
    timeline_path = Path(args.timeline).expanduser()
    if not timeline_path.is_file():
        print(f"[錯誤] 找不到 timeline.json：{timeline_path}", file=sys.stderr)
        return 1

    timeline = json.loads(timeline_path.read_text(encoding="utf-8"))
    entries = list(timeline.get("entries") or [])
    if not entries:
        print("[錯誤] timeline.json 沒有任何條目。", file=sys.stderr)
        return 1

    translations = _load_translations(args.translations)
    expected_indices = [int(e["index"]) for e in entries]
    expected_set = set(expected_indices)
    provided_set = set(translations.keys())

    missing = [idx for idx in expected_indices if idx not in translations or not translations[idx]]
    extra = sorted(provided_set - expected_set)
    if missing or extra:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "譯文索引驗證失敗，請補齊缺漏或移除多餘索引後重新 merge。",
                    "missingIndices": missing,
                    "extraIndices": extra,
                },
                ensure_ascii=False,
                indent=2,
            ),
            file=sys.stderr,
        )
        return 5

    cues = [
        {
            "index": int(e["index"]),
            "start": str(e["start"]),
            "end": str(e["end"]),
            "en": str(e["text"]),
            "zh": translations[int(e["index"])],
        }
        for e in entries
    ]

    desired = (
        Path(args.out).expanduser()
        if args.out
        else default_output_path(str(timeline.get("input") or "subtitles"), timeline.get("title"))
    )
    out_path = choose_non_clobber_path(desired)
    out_path.write_text(build_bilingual_srt(cues), encoding="utf-8")

    install_info = find_echosub_install(data_dir=data_dir)
    update_msg = (
        None
        if args.no_update_check
        else check_for_skill_update(
            install_version=install_info.version if install_info else None,
            data_dir=data_dir,
        )
    )
    notice = NO_ECHOSUB_NOTICE if timeline.get("mode") == "no-echosub-direct" else None
    summary = {
        "ok": True,
        "outputPath": str(out_path),
        "count": len(cues),
        "translatorSource": "agent",
        "mode": timeline.get("mode"),
        "notice": notice,
        "updateNotice": update_msg,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if update_msg:
        print(update_msg)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="EchoSub 代理技能執行腳本")
    sub = parser.add_subparsers(dest="command", required=True)

    p_loc = sub.add_parser("locate", help="四層定位本機 EchoSub")
    p_loc.add_argument("--save-path", help="記住使用者提供的 EchoSub 資料夾或 EchoSub.exe 路徑")
    p_loc.set_defaults(func=cmd_locate)

    p_run = sub.add_parser("run", help="透過 EchoSub 後端串流翻譯（本地模型或雲端 API）")
    p_run.add_argument("--input", required=True, help="YouTube／影音網址、本地影音或 SRT/VTT 路徑")
    p_run.add_argument("--quality", choices=("fast", "high"), default="fast")
    p_run.add_argument("--source-lang")
    p_run.add_argument("--target-lang")
    p_run.add_argument("--out")
    p_run.add_argument("--no-update-check", action="store_true")
    p_run.set_defaults(func=cmd_run)

    p_ext = sub.add_parser("extract", help="鎖定時間軸並匯出純文字批次供代理直翻")
    p_ext.add_argument("--input", required=True, help="YouTube／影音網址、本地影音或 SRT/VTT 路徑")
    p_ext.add_argument("--source-lang")
    p_ext.add_argument("--work-dir", help="工作暫存資料夾（省略時自動建立）")
    p_ext.add_argument("--batch-size", type=int, default=50)
    p_ext.add_argument(
        "--allow-no-echosub",
        action="store_true",
        help="未安裝 EchoSub 時允許直接解析本機 SRT/VTT（或本地影片同名字幕）",
    )
    p_ext.set_defaults(func=cmd_extract)

    p_merge = sub.add_parser("merge", help="驗證代理譯文索引並合回鎖定時間軸輸出雙語 SRT")
    p_merge.add_argument("--timeline", required=True, help="extract 產生的 timeline.json")
    p_merge.add_argument(
        "--translations",
        nargs="+",
        required=True,
        help="代理譯文 JSON 檔案或包含多批 JSON 的資料夾",
    )
    p_merge.add_argument("--out")
    p_merge.add_argument("--no-update-check", action="store_true")
    p_merge.set_defaults(func=cmd_merge)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
