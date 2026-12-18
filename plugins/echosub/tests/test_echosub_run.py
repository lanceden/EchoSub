from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.util
import json
from pathlib import Path
import sys
import threading
import time

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "echosub_run.py"
spec = importlib.util.spec_from_file_location("echosub_run", SCRIPT_PATH)
assert spec and spec.loader
echosub_run = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = echosub_run
spec.loader.exec_module(echosub_run)


def _create_fake_install(root: Path, name: str = "EchoSub-0.11.0") -> Path:
    folder = root / name
    (folder / "resources" / "echosub-api").mkdir(parents=True)
    py_dir = folder / "resources" / "python"
    py_dir.mkdir(parents=True)
    (py_dir / "python.exe").write_bytes(b"fake-python")
    (folder / "EchoSub.exe").write_bytes(b"fake-exe")
    return folder


class _FakeServer:
    def __init__(self, handler_cls):
        self.httpd = HTTPServer(("127.0.0.1", 0), handler_cls)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.httpd.shutdown()
        self.httpd.server_close()


def test_locate_four_layers_and_stale_fallback(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    scan_root = tmp_path / "Downloads"
    scan_root.mkdir()

    # 失效的 install.json 應自動退回到第 3 層掃描
    (data_dir / "install.json").write_text(
        json.dumps(
            {
                "version": "0.11.0",
                "exePath": str(tmp_path / "missing" / "EchoSub.exe"),
                "apiDir": str(tmp_path / "missing" / "resources" / "echosub-api"),
                "pythonPath": str(tmp_path / "missing" / "resources" / "python" / "python.exe"),
            }
        ),
        encoding="utf-8",
    )
    scanned = _create_fake_install(scan_root)

    info = echosub_run.find_echosub_install(data_dir=data_dir, scan_roots=[scan_root])
    assert info is not None
    assert info.source == "scan"
    assert Path(info.api_dir) == scanned / "resources" / "echosub-api"

    # 第 4 層手動指定寫入 skill.json 後應優先採用
    custom = _create_fake_install(tmp_path / "CustomApps", "EchoSub")
    saved = echosub_run.save_skill_install_path(str(custom), data_dir=data_dir)
    assert saved.source == "skill.json"

    info2 = echosub_run.find_echosub_install(data_dir=data_dir, scan_roots=[scan_root])
    assert info2 is not None
    assert info2.source == "skill.json"
    assert Path(info2.api_dir) == custom / "resources" / "echosub-api"


def test_parse_srt_and_vtt_and_build_bilingual():
    vtt = (
        "WEBVTT\n\n"
        "00:01.000 --> 00:02.500 align:start\n"
        "Hello world\n\n"
        "00:00:03.000 --> 00:00:04.250\n"
        "Second line\n"
    )
    entries = echosub_run.parse_srt_or_vtt(vtt)
    assert len(entries) == 2
    assert entries[0] == {
        "index": 1,
        "start": "00:00:01,000",
        "end": "00:00:02,500",
        "text": "Hello world",
    }
    srt = echosub_run.build_bilingual_srt(
        [
            {"start": "00:00:01,000", "end": "00:00:02,500", "zh": "你好世界", "en": "Hello world"},
        ]
    )
    assert "1\n00:00:01,000 --> 00:00:02,500\n你好世界\nHello world\n" == srt


def test_choose_non_clobber_path(tmp_path: Path):
    base = tmp_path / "demo.bilingual.srt"
    first = echosub_run.choose_non_clobber_path(base)
    assert first == base
    first.write_text("v1", encoding="utf-8")

    second = echosub_run.choose_non_clobber_path(base)
    assert second == tmp_path / "demo.bilingual (1).srt"
    second.write_text("v2", encoding="utf-8")

    third = echosub_run.choose_non_clobber_path(base)
    assert third == tmp_path / "demo.bilingual (2).srt"


def test_update_check_local_and_online_cache(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()

    # 1. 零網路本地比對 install.json 版本
    local_msg = echosub_run.check_for_skill_update(
        install_version="0.12.0",
        data_dir=data_dir,
        online=False,
    )
    assert local_msg is not None
    assert "0.12.0" in local_msg

    # 2. 低頻線上檢查 + 24 小時快取限頻
    hits = {"count": 0}

    class ReleaseHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits["count"] += 1
            body = json.dumps({"tag_name": "v0.13.0"}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    with _FakeServer(ReleaseHandler) as srv:
        url = f"http://127.0.0.1:{srv.port}/latest"
        t0 = 1_700_000_000.0
        msg1 = echosub_run.check_for_skill_update(
            data_dir=data_dir, online=True, releases_api_url=url, now=t0
        )
        msg2 = echosub_run.check_for_skill_update(
            data_dir=data_dir, online=True, releases_api_url=url, now=t0 + 3600
        )
        assert msg1 is not None and "0.13.0" in msg1
        assert msg2 is not None and "0.13.0" in msg2
        assert hits["count"] == 1


def test_route_a_run_ndjson_stream(tmp_path: Path, monkeypatch, capsys):
    class FakeBackendHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/health":
                payload = {"status": "ok", "app": "echosub"}
            elif self.path == "/settings":
                payload = {
                    "configured": True,
                    "translator_backend": "openai",
                    "supports_high_quality_batch": True,
                }
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode("utf-8"))

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length)
            assert self.path == "/url/translate_stream"
            events = [
                {"type": "status", "stage": "fetching", "message": "抓取中", "title": "My Video"},
                {
                    "type": "cue",
                    "index": 1,
                    "start": "00:00:01,000",
                    "end": "00:00:03,000",
                    "en": "Hello",
                    "zh": "你好",
                },
                {"type": "done", "title": "My Video"},
            ]
            body = "\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n"
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.end_headers()
            self.wfile.write(body.encode("utf-8"))

        def log_message(self, format, *args):
            pass

    monkeypatch.setenv("ECHOSUB_DATA_DIR", str(tmp_path / "data"))
    with _FakeServer(FakeBackendHandler) as srv:
        monkeypatch.setattr(echosub_run, "PROBE_PORTS", (srv.port,))
        out_file = tmp_path / "out.srt"
        code = echosub_run.main(
            [
                "run",
                "--input",
                "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                "--quality",
                "high",
                "--out",
                str(out_file),
                "--no-update-check",
            ]
        )
        assert code == 0
        assert out_file.is_file()
        content = out_file.read_text(encoding="utf-8")
        assert "你好\nHello" in content


def test_route_b_extract_no_echosub_sibling_srt_and_strict_merge(
    tmp_path: Path, monkeypatch, capsys
):
    monkeypatch.setenv("ECHOSUB_DATA_DIR", str(tmp_path / "empty_data"))
    monkeypatch.setattr(echosub_run, "PROBE_PORTS", ())
    monkeypatch.setattr(echosub_run, "_default_scan_roots", lambda: [])

    video = tmp_path / "movie.mp4"
    video.write_bytes(b"fake-video")
    sibling = tmp_path / "movie.srt"
    sibling.write_text(
        "1\n00:00:01,000 --> 00:00:02,000\nLine one\n\n"
        "2\n00:00:03,000 --> 00:00:04,000\nLine two\n",
        encoding="utf-8",
    )

    work_dir = tmp_path / "work"
    code = echosub_run.main(
        [
            "extract",
            "--input",
            str(video),
            "--work-dir",
            str(work_dir),
            "--batch-size",
            "10",
            "--allow-no-echosub",
        ]
    )
    assert code == 0
    ext_out = json.loads(capsys.readouterr().out)
    assert ext_out["mode"] == "no-echosub-direct"
    assert "取決於目前對話代理的表現" in ext_out["notice"]
    assert ext_out["count"] == 2

    # 確認 batch 檔案不含時間戳
    batch_data = json.loads(Path(ext_out["batchFiles"][0]).read_text(encoding="utf-8"))
    assert batch_data == [{"index": 1, "text": "Line one"}, {"index": 2, "text": "Line two"}]

    # 缺漏索引時 merge 必須失敗並回報 missingIndices
    bad_tr = work_dir / "bad.json"
    bad_tr.write_text(json.dumps([{"index": 1, "zh": "第一行"}]), encoding="utf-8")
    code_bad = echosub_run.main(
        [
            "merge",
            "--timeline",
            ext_out["timelinePath"],
            "--translations",
            str(bad_tr),
            "--out",
            str(tmp_path / "bad.srt"),
            "--no-update-check",
        ]
    )
    assert code_bad == 5
    err_payload = json.loads(capsys.readouterr().err)
    assert err_payload["missingIndices"] == [2]

    # 補齊後應成功合回鎖定時間軸
    good_tr = work_dir / "good.json"
    good_tr.write_text(
        json.dumps([{"index": 1, "zh": "第一行"}, {"index": 2, "zh": "第二行"}]),
        encoding="utf-8",
    )
    final_srt = tmp_path / "final.srt"
    code_ok = echosub_run.main(
        [
            "merge",
            "--timeline",
            ext_out["timelinePath"],
            "--translations",
            str(good_tr),
            "--out",
            str(final_srt),
            "--no-update-check",
        ]
    )
    assert code_ok == 0
    text = final_srt.read_text(encoding="utf-8")
    assert "00:00:01,000 --> 00:00:02,000\n第一行\nLine one" in text
    assert "00:00:03,000 --> 00:00:04,000\n第二行\nLine two" in text
