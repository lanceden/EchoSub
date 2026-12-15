import sys
import types

from services import media_tools


def test_prefers_bundled_ffmpeg(monkeypatch):
    media_tools.find_ffmpeg.cache_clear()
    fake = types.SimpleNamespace(get_ffmpeg_exe=lambda: "C:/bundled/ffmpeg-win-x86_64-v9.exe")
    monkeypatch.setitem(sys.modules, "imageio_ffmpeg", fake)
    monkeypatch.setattr(media_tools.shutil, "which", lambda _name: "C:/system/ffmpeg.exe")

    assert media_tools.ffmpeg_options() == {"ffmpeg_location": "C:/bundled/ffmpeg-win-x86_64-v9.exe"}
    media_tools.find_ffmpeg.cache_clear()


def test_falls_back_to_system_ffmpeg(monkeypatch):
    media_tools.find_ffmpeg.cache_clear()

    def missing():
        raise RuntimeError("no binary")

    monkeypatch.setitem(sys.modules, "imageio_ffmpeg", types.SimpleNamespace(get_ffmpeg_exe=missing))
    monkeypatch.setattr(media_tools.shutil, "which", lambda _name: None)

    assert media_tools.find_ffmpeg() is None
    assert media_tools.ffmpeg_options() == {}
    media_tools.find_ffmpeg.cache_clear()
