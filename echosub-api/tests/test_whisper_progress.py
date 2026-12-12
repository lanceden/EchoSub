import asyncio
from types import SimpleNamespace

from routes.translate import _format_clock, _make_whisper_progress
from services.transcriber import _report_segment_progress


def test_report_segment_progress_passes_segments_and_reports():
    segs = [SimpleNamespace(end=10.0), SimpleNamespace(end=50.0), SimpleNamespace(end=120.0)]
    calls: list[tuple[float, float]] = []
    out = list(_report_segment_progress(iter(segs), 100.0, lambda p, d: calls.append((p, d))))
    assert out == segs
    assert calls == [(10.0, 100.0), (50.0, 100.0), (100.0, 100.0)]  # 超出總長會被截斷


def test_report_segment_progress_unknown_duration_skips_callback():
    segs = [SimpleNamespace(end=1.0)]
    calls: list = []
    assert list(_report_segment_progress(segs, 0.0, lambda p, d: calls.append(1))) == segs
    assert calls == []


def test_format_clock():
    assert _format_clock(65) == "01:05"
    assert _format_clock(3725) == "1:02:05"


def test_make_whisper_progress_dedupes_and_sets_job_progress():
    updates: list[tuple[str, str, int | None]] = []

    class FakeJob:
        stage = "whisper"

        async def set_status(self, message, *, stage=None, total=None, progress=None):
            updates.append((message, stage, progress))

    async def run():
        job = FakeJob()
        report = _make_whisper_progress(job, "辨識中")
        await asyncio.to_thread(report, 10.0, 100.0)
        await asyncio.to_thread(report, 10.5, 100.0)  # 同為 10%，不重複推送
        await asyncio.to_thread(report, 100.0, 100.0)  # 上限 99%
        await asyncio.sleep(0.05)
        job.stage = "translating"
        await asyncio.to_thread(report, 50.0, 100.0)  # 已離開 whisper 階段，忽略
        await asyncio.sleep(0.05)

    asyncio.run(run())
    assert [u[2] for u in updates] == [10, 99]
    assert updates[0][0] == "辨識中 10%（00:10 / 01:40）"
