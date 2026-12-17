from __future__ import annotations

import json
import logging
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any

logger = logging.getLogger(__name__)


def _extract_file_name(kind: str, source_label: str, media_path: str | None) -> str:
    label = source_label.strip()
    if label.startswith(("http://", "https://")):
        return label
    if kind == "media":
        candidate = label or media_path
        if candidate:
            return Path(candidate).name
    return label


class JobDatabase:
    """使用 SQLite 永久保存翻譯紀錄、影片名稱／路徑與逐句雙語字幕。"""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            str(self._db_path),
            check_same_thread=False,
            timeout=15.0,
        )
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    source_label TEXT NOT NULL,
                    file_name TEXT NOT NULL DEFAULT '',
                    video_url TEXT,
                    media_path TEXT,
                    remote_stream_url TEXT,
                    remote_headers TEXT NOT NULL DEFAULT '{}',
                    remote_is_hls INTEGER NOT NULL DEFAULT 0,
                    source_lang TEXT NOT NULL DEFAULT 'en',
                    target_lang TEXT NOT NULL DEFAULT 'zh-TW',
                    status TEXT NOT NULL DEFAULT 'running',
                    stage TEXT NOT NULL DEFAULT 'queued',
                    message TEXT NOT NULL DEFAULT '',
                    total INTEGER,
                    error TEXT,
                    last_position_ms INTEGER NOT NULL DEFAULT 0,
                    replaces_job_id TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS glossary (
                    term TEXT PRIMARY KEY COLLATE NOCASE,
                    translation TEXT NOT NULL,
                    updated_at REAL NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS source_entries (
                    job_id TEXT NOT NULL,
                    entry_index INTEGER NOT NULL,
                    start_ts TEXT NOT NULL,
                    end_ts TEXT NOT NULL,
                    text TEXT NOT NULL,
                    PRIMARY KEY (job_id, entry_index),
                    FOREIGN KEY (job_id) REFERENCES jobs(job_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS cues (
                    job_id TEXT NOT NULL,
                    cue_index INTEGER NOT NULL,
                    start_ms INTEGER NOT NULL,
                    end_ms INTEGER NOT NULL,
                    start_ts TEXT,
                    end_ts TEXT,
                    zh TEXT,
                    en TEXT,
                    PRIMARY KEY (job_id, cue_index),
                    FOREIGN KEY (job_id) REFERENCES jobs(job_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS job_summaries (
                    job_id TEXT PRIMARY KEY,
                    summary_md TEXT NOT NULL,
                    chapters_json TEXT NOT NULL DEFAULT '[]',
                    backend_name TEXT NOT NULL DEFAULT '',
                    model_name TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    FOREIGN KEY (job_id) REFERENCES jobs(job_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS queue_items (
                    item_id TEXT PRIMARY KEY,
                    batch_id TEXT NOT NULL,
                    position INTEGER NOT NULL,
                    kind TEXT NOT NULL,
                    source_value TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    source_lang TEXT NOT NULL DEFAULT 'en',
                    target_lang TEXT NOT NULL DEFAULT 'zh-TW',
                    status TEXT NOT NULL DEFAULT 'pending',
                    job_id TEXT,
                    error TEXT,
                    summary_status TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    FOREIGN KEY (job_id) REFERENCES jobs(job_id) ON DELETE SET NULL
                );

                -- 翻譯完成（done）的任務把逐句資料整包壓成 JSON 存這裡，並刪除 cues／source_entries 的逐句列；
                -- 同一任務不會同時有封存與逐句資料（寫入逐句前會先展開封存）。
                CREATE TABLE IF NOT EXISTS job_archives (
                    job_id TEXT PRIMARY KEY,
                    cues_json TEXT NOT NULL DEFAULT '[]',
                    source_json TEXT NOT NULL DEFAULT '[]',
                    cue_count INTEGER NOT NULL DEFAULT 0,
                    source_count INTEGER NOT NULL DEFAULT 0,
                    archived_at REAL NOT NULL,
                    FOREIGN KEY (job_id) REFERENCES jobs(job_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_jobs_updated_at ON jobs(updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_jobs_file_name ON jobs(file_name COLLATE NOCASE);
                CREATE INDEX IF NOT EXISTS idx_queue_items_status_pos
                    ON queue_items(status, position ASC, created_at ASC);
                CREATE INDEX IF NOT EXISTS idx_jobs_source_label ON jobs(source_label COLLATE NOCASE);
                """
            )
            # 向下相容舊版資料庫：補上 last_position_ms 欄位
            cols = {
                row["name"]
                for row in self._conn.execute("PRAGMA table_info(jobs)").fetchall()
            }
            if "last_position_ms" not in cols:
                self._conn.execute(
                    "ALTER TABLE jobs ADD COLUMN last_position_ms INTEGER NOT NULL DEFAULT 0"
                )
            if "replaces_job_id" not in cols:
                self._conn.execute("ALTER TABLE jobs ADD COLUMN replaces_job_id TEXT")
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def upsert_job(
        self,
        *,
        job_id: str,
        kind: str,
        source_label: str,
        file_name: str | None = None,
        video_url: str | None,
        media_path: str | None,
        remote_stream_url: str | None,
        remote_headers: dict[str, str],
        remote_is_hls: bool,
        source_lang: str,
        target_lang: str,
        status: str,
        stage: str,
        message: str,
        total: int | None,
        error: str | None,
        created_at: float,
        updated_at: float,
        last_position_ms: int | None = None,
        source_entries: list[dict[str, Any]] | None = None,
        replaces_job_id: str | None = None,
    ) -> None:
        resolved_file_name = (
            file_name.strip()
            if file_name and file_name.strip()
            else _extract_file_name(kind, source_label, media_path)
        )
        pos_ms = max(0, int(last_position_ms)) if last_position_ms is not None else 0
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO jobs (
                    job_id, kind, source_label, file_name, video_url, media_path,
                    remote_stream_url, remote_headers, remote_is_hls,
                    source_lang, target_lang, status, stage, message, total, error,
                    last_position_ms, created_at, updated_at, replaces_job_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    kind = excluded.kind,
                    source_label = excluded.source_label,
                    file_name = excluded.file_name,
                    video_url = excluded.video_url,
                    media_path = excluded.media_path,
                    remote_stream_url = excluded.remote_stream_url,
                    remote_headers = excluded.remote_headers,
                    remote_is_hls = excluded.remote_is_hls,
                    source_lang = excluded.source_lang,
                    target_lang = excluded.target_lang,
                    status = excluded.status,
                    stage = excluded.stage,
                    message = excluded.message,
                    total = excluded.total,
                    error = excluded.error,
                    last_position_ms = CASE
                        WHEN ? IS NOT NULL THEN excluded.last_position_ms
                        ELSE jobs.last_position_ms
                    END,
                    updated_at = excluded.updated_at,
                    replaces_job_id = excluded.replaces_job_id
                """,
                (
                    job_id,
                    kind,
                    source_label,
                    resolved_file_name,
                    video_url,
                    media_path,
                    remote_stream_url,
                    json.dumps(remote_headers or {}, ensure_ascii=False),
                    1 if remote_is_hls else 0,
                    source_lang,
                    target_lang,
                    status,
                    stage,
                    message,
                    total,
                    error,
                    pos_ms,
                    created_at,
                    updated_at,
                    replaces_job_id,
                    last_position_ms,
                ),
            )
            write_sources = source_entries is not None and len(source_entries) > 0
            if write_sources and self._has_archive_locked(job_id):
                if status == "done":
                    # 已完成任務的原文不會再變動，封存內已有，不必展開重寫
                    write_sources = False
                else:
                    self._unarchive_locked(job_id)
            if write_sources:
                assert source_entries is not None
                self._insert_source_rows_locked(job_id, source_entries)
            self._conn.commit()

    # ---- 完成任務整包封存（JSON） -------------------------------------------------

    @staticmethod
    def _cue_row_to_dict(r: sqlite3.Row) -> dict[str, Any]:
        return {
            "index": r["cue_index"],
            "start_ms": r["start_ms"],
            "end_ms": r["end_ms"],
            "start": r["start_ts"],
            "end": r["end_ts"],
            "zh": r["zh"],
            "en": r["en"],
        }

    @staticmethod
    def _source_row_to_dict(r: sqlite3.Row) -> dict[str, Any]:
        return {
            "index": r["entry_index"],
            "start": r["start_ts"],
            "end": r["end_ts"],
            "text": r["text"],
        }

    def _has_archive_locked(self, job_id: str) -> bool:
        return (
            self._conn.execute(
                "SELECT 1 FROM job_archives WHERE job_id = ?", (job_id,)
            ).fetchone()
            is not None
        )

    def _read_archive_locked(
        self, job_id: str
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]] | None:
        """回傳 (source_entries, cues)；沒有封存時回傳 None。"""
        row = self._conn.execute(
            "SELECT cues_json, source_json FROM job_archives WHERE job_id = ?",
            (job_id,),
        ).fetchone()
        if row is None:
            return None
        cues = json.loads(row["cues_json"] or "[]")
        sources = json.loads(row["source_json"] or "[]")
        return (
            sources if isinstance(sources, list) else [],
            cues if isinstance(cues, list) else [],
        )

    def _write_archive_locked(
        self,
        job_id: str,
        source_entries: list[dict[str, Any]],
        cues: list[dict[str, Any]],
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO job_archives (
                job_id, cues_json, source_json, cue_count, source_count, archived_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                cues_json = excluded.cues_json,
                source_json = excluded.source_json,
                cue_count = excluded.cue_count,
                source_count = excluded.source_count,
                archived_at = excluded.archived_at
            """,
            (
                job_id,
                json.dumps(cues, ensure_ascii=False, separators=(",", ":")),
                json.dumps(source_entries, ensure_ascii=False, separators=(",", ":")),
                len(cues),
                len(source_entries),
                time.time(),
            ),
        )

    def _unarchive_locked(self, job_id: str) -> None:
        """把封存展開回逐句列並刪除封存（不 commit，由呼叫端與後續寫入同一個 transaction 提交）。"""
        archived = self._read_archive_locked(job_id)
        if archived is None:
            return
        sources, cues = archived
        self._insert_source_rows_locked(job_id, sources)
        self._insert_cue_rows_locked(job_id, cues)
        self._conn.execute("DELETE FROM job_archives WHERE job_id = ?", (job_id,))

    def _insert_source_rows_locked(
        self, job_id: str, source_entries: list[dict[str, Any]]
    ) -> None:
        if not source_entries:
            return
        self._conn.executemany(
            """
            INSERT OR REPLACE INTO source_entries (
                job_id, entry_index, start_ts, end_ts, text
            ) VALUES (?, ?, ?, ?, ?)
            """,
            [
                (
                    job_id,
                    int(item.get("index", idx + 1)),
                    str(item.get("start", "")),
                    str(item.get("end", "")),
                    str(item.get("text", "")),
                )
                for idx, item in enumerate(source_entries)
            ],
        )

    def _insert_cue_rows_locked(self, job_id: str, cues: list[dict[str, Any]]) -> None:
        if not cues:
            return
        self._conn.executemany(
            """
            INSERT OR REPLACE INTO cues (
                job_id, cue_index, start_ms, end_ms, start_ts, end_ts, zh, en
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    job_id,
                    int(cue.get("index", idx + 1)),
                    int(cue.get("start_ms", 0)),
                    int(cue.get("end_ms", 0)),
                    cue.get("start"),
                    cue.get("end"),
                    cue.get("zh"),
                    cue.get("en"),
                )
                for idx, cue in enumerate(cues)
            ],
        )

    def is_archived(self, job_id: str) -> bool:
        with self._lock:
            return self._has_archive_locked(job_id)

    def archive_job(self, job_id: str) -> bool:
        """把已完成任務的逐句字幕與原文整包壓成 JSON 並刪除逐句列。

        寫入封存與刪除逐句列在同一個 transaction，失敗會整個回滾。只處理 status 為 done 的任務；
        沒有逐句資料（已封存或本來就是空的）時不做事。回傳是否實際封存。
        """
        with self._lock:
            row = self._conn.execute(
                "SELECT status FROM jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
            if row is None or row["status"] != "done":
                return False
            cue_rows = self._conn.execute(
                """
                SELECT cue_index, start_ms, end_ms, start_ts, end_ts, zh, en
                FROM cues WHERE job_id = ? ORDER BY cue_index ASC
                """,
                (job_id,),
            ).fetchall()
            src_rows = self._conn.execute(
                """
                SELECT entry_index, start_ts, end_ts, text
                FROM source_entries WHERE job_id = ? ORDER BY entry_index ASC
                """,
                (job_id,),
            ).fetchall()
            if not cue_rows and not src_rows:
                return False
            cues = [self._cue_row_to_dict(r) for r in cue_rows]
            sources = [self._source_row_to_dict(r) for r in src_rows]
            try:
                existing = self._read_archive_locked(job_id)
                if existing is not None:
                    # 理論上不會發生（寫逐句前都會先展開）；保險起見以逐句列覆蓋同 index 的封存內容
                    old_src, old_cues = existing
                    cues = self._merge_by_index(old_cues, cues)
                    sources = self._merge_by_index(old_src, sources)
                self._write_archive_locked(job_id, sources, cues)
                self._conn.execute("DELETE FROM cues WHERE job_id = ?", (job_id,))
                self._conn.execute(
                    "DELETE FROM source_entries WHERE job_id = ?", (job_id,)
                )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
            return True

    @staticmethod
    def _merge_by_index(
        base: list[dict[str, Any]], override: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        merged = {int(item.get("index", 0)): item for item in base}
        for item in override:
            merged[int(item.get("index", 0))] = item
        return [merged[k] for k in sorted(merged)]

    def archive_done_jobs(self) -> int:
        """遷移：把仍以逐句列保存的已完成任務全部封存。可重複執行，每個任務各自一個 transaction。"""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT j.job_id FROM jobs j
                WHERE j.status = 'done'
                  AND (
                    EXISTS (SELECT 1 FROM cues c WHERE c.job_id = j.job_id)
                    OR EXISTS (SELECT 1 FROM source_entries s WHERE s.job_id = j.job_id)
                  )
                """
            ).fetchall()
        archived = 0
        for r in rows:
            try:
                if self.archive_job(r["job_id"]):
                    archived += 1
            except Exception:
                logger.warning("封存已完成任務失敗 (%s)", r["job_id"], exc_info=True)
        if archived:
            logger.info("已將 %d 筆已完成任務的逐句字幕封存為 JSON", archived)
        return archived

    def compact_if_needed(
        self, *, min_free_ratio: float = 0.2, min_free_pages: int = 256
    ) -> bool:
        """空閒頁面夠多時執行 VACUUM，把刪除逐句列後留下的空間還給系統。

        刪除資料後 SQLite 只會重複利用空間、不會縮小檔案。門檻同時要求比例與頁數（預設 256 頁，
        約 1 MB），避免小資料庫每次啟動都白做。應在尚未有任務寫入時（啟動階段）呼叫。回傳是否執行。
        """
        with self._lock:
            page_count = int(self._conn.execute("PRAGMA page_count").fetchone()[0])
            free_pages = int(self._conn.execute("PRAGMA freelist_count").fetchone()[0])
            if page_count <= 0 or free_pages < min_free_pages:
                return False
            if free_pages / page_count < min_free_ratio:
                return False
            page_size = int(self._conn.execute("PRAGMA page_size").fetchone()[0])
            started = time.monotonic()
            self._conn.commit()  # VACUUM 不能在 transaction 內執行
            self._conn.execute("VACUUM")
            self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            logger.info(
                "已壓縮資料庫，釋放約 %.1f MB（%.1f 秒）",
                free_pages * page_size / 1024 / 1024,
                time.monotonic() - started,
            )
            return True

    def checkpoint(self) -> None:
        """把 WAL 內的資料全部寫回主檔並清空 WAL。

        桌面版關閉時以 taskkill /F 結束後端，SQLite 沒機會在關閉時 checkpoint，
        所以在啟動階段（尚無任務寫入）做一次，讓單獨複製 echosub.db 也是完整備份。
        """
        with self._lock:
            self._conn.commit()
            self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    # ---------------------------------------------------------------------------

    def upsert_cue(self, job_id: str, cue: dict[str, Any], updated_at: float) -> None:
        with self._lock:
            self._unarchive_locked(job_id)
            self._conn.execute(
                """
                INSERT OR REPLACE INTO cues (
                    job_id, cue_index, start_ms, end_ms, start_ts, end_ts, zh, en
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    int(cue.get("index", 0)),
                    int(cue.get("start_ms", 0)),
                    int(cue.get("end_ms", 0)),
                    cue.get("start"),
                    cue.get("end"),
                    cue.get("zh"),
                    cue.get("en"),
                ),
            )
            self._conn.execute(
                "UPDATE jobs SET updated_at = ? WHERE job_id = ?",
                (updated_at, job_id),
            )
            self._conn.commit()

    def replace_cues(self, job_id: str, cues: list[dict[str, Any]]) -> None:
        with self._lock:
            # 整批取代字幕：先展開封存保留原文，再清掉舊字幕
            self._unarchive_locked(job_id)
            self._conn.execute("DELETE FROM cues WHERE job_id = ?", (job_id,))
            self._insert_cue_rows_locked(job_id, cues)
            self._conn.commit()

    def load_all_jobs(self) -> list[dict[str, Any]]:
        """載入資料庫內所有任務紀錄（含字幕與原文段落）。"""
        results: list[dict[str, Any]] = []
        for data in self.load_job_index():
            source_entries, cues = self.load_job_content(
                data["job_id"], total=data["total"]
            )
            data["source_entries"] = source_entries
            data["cues"] = cues
            results.append(data)
        return results

    def load_job_index(self) -> list[dict[str, Any]]:
        """啟動用輕量載入：只讀 jobs metadata 與每個任務的句數，不載入字幕與原文內容。"""
        with self._lock:
            job_rows = self._conn.execute(
                "SELECT * FROM jobs ORDER BY created_at ASC"
            ).fetchall()
            cue_counts = {
                r["job_id"]: int(r["n"])
                for r in self._conn.execute(
                    "SELECT job_id, COUNT(*) AS n FROM cues GROUP BY job_id"
                ).fetchall()
            }
            source_counts = {
                r["job_id"]: int(r["n"])
                for r in self._conn.execute(
                    "SELECT job_id, COUNT(*) AS n FROM source_entries GROUP BY job_id"
                ).fetchall()
            }
            for r in self._conn.execute(
                "SELECT job_id, cue_count, source_count FROM job_archives"
            ).fetchall():
                cue_counts[r["job_id"]] = int(r["cue_count"])
                source_counts[r["job_id"]] = int(r["source_count"])

        results: list[dict[str, Any]] = []
        for row in job_rows:
            job_id = row["job_id"]
            try:
                headers = json.loads(row["remote_headers"] or "{}")
            except json.JSONDecodeError:
                headers = {}
            results.append(
                {
                    "job_id": job_id,
                    "kind": row["kind"],
                    "source_label": row["source_label"],
                    "file_name": row["file_name"],
                    "video_url": row["video_url"],
                    "media_path": row["media_path"],
                    "remote_stream_url": row["remote_stream_url"],
                    "remote_headers": headers,
                    "remote_is_hls": bool(row["remote_is_hls"]),
                    "source_lang": row["source_lang"],
                    "target_lang": row["target_lang"],
                    "status": row["status"],
                    "replaces_job_id": row["replaces_job_id"],
                    "stage": row["stage"],
                    "message": row["message"],
                    "total": row["total"],
                    "error": row["error"],
                    "last_position_ms": int(row["last_position_ms"] or 0),
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                    "cue_count": cue_counts.get(job_id, 0),
                    "source_count": source_counts.get(job_id, 0),
                }
            )
        return results

    def load_job_content(
        self, job_id: str, *, total: int | None = None
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """讀取單一任務的原文段落與雙語字幕，回傳 (source_entries, cues)；已封存的任務從 JSON 讀取。"""
        with self._lock:
            archived = self._read_archive_locked(job_id)
            if archived is not None:
                source_entries, raw_cues = archived
            else:
                src_rows = self._conn.execute(
                    """
                    SELECT entry_index, start_ts, end_ts, text
                    FROM source_entries
                    WHERE job_id = ?
                    ORDER BY entry_index ASC
                    """,
                    (job_id,),
                ).fetchall()
                cue_rows = self._conn.execute(
                    """
                    SELECT cue_index, start_ms, end_ms, start_ts, end_ts, zh, en
                    FROM cues
                    WHERE job_id = ?
                    ORDER BY cue_index ASC
                    """,
                    (job_id,),
                ).fetchall()
                source_entries = [self._source_row_to_dict(r) for r in src_rows]
                raw_cues = [self._cue_row_to_dict(r) for r in cue_rows]

        cue_total = total or len(raw_cues)
        cues = [
            {
                "index": c.get("index"),
                "total": cue_total,
                "start_ms": c.get("start_ms"),
                "end_ms": c.get("end_ms"),
                "start": c.get("start"),
                "end": c.get("end"),
                "zh": c.get("zh"),
                "en": c.get("en"),
            }
            for c in raw_cues
        ]
        return source_entries, cues

    def list_job_summaries(
        self, *, query: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        with self._lock:
            params: list[Any] = []
            where_clause = ""
            if query and query.strip():
                like = f"%{query.strip()}%"
                where_clause = (
                    "WHERE j.file_name LIKE ? COLLATE NOCASE "
                    "OR j.source_label LIKE ? COLLATE NOCASE"
                )
                params.extend([like, like])
            params.append(max(1, min(limit, 500)))

            rows = self._conn.execute(
                f"""
                SELECT
                    j.job_id,
                    j.kind,
                    j.source_label,
                    j.file_name,
                    j.video_url,
                    j.media_path,
                    j.remote_is_hls,
                    j.source_lang,
                    j.target_lang,
                    j.status,
                    j.stage,
                    j.message,
                    j.total,
                    j.error,
                    j.last_position_ms,
                    j.created_at,
                    j.updated_at,
                    COALESCE(
                        a.cue_count,
                        (SELECT COUNT(*) FROM cues c WHERE c.job_id = j.job_id)
                    ) AS completed,
                    COALESCE(
                        a.source_count,
                        (SELECT COUNT(*) FROM source_entries s WHERE s.job_id = j.job_id)
                    ) AS source_count
                FROM jobs j
                LEFT JOIN job_archives a ON a.job_id = j.job_id
                {where_clause}
                ORDER BY j.updated_at DESC
                LIMIT ?
                """,
                params,
            ).fetchall()

            summaries: list[dict[str, Any]] = []
            for r in rows:
                completed = int(r["completed"] or 0)
                source_count = int(r["source_count"] or 0)
                status = r["status"]
                can_resume = (
                    source_count > 0
                    and completed < source_count
                    and status in {"cancelled", "error"}
                )
                media_path = r["media_path"]
                media_exists = bool(media_path and Path(media_path).is_file())
                summaries.append(
                    {
                        "job_id": r["job_id"],
                        "kind": r["kind"],
                        "source_label": r["source_label"],
                        "file_name": r["file_name"] or r["source_label"],
                        "video_url": r["video_url"],
                        "media_path": media_path,
                        "media_exists": media_exists,
                        "is_hls": bool(r["remote_is_hls"]),
                        "source_lang": r["source_lang"],
                        "target_lang": r["target_lang"],
                        "status": status,
                        "stage": r["stage"],
                        "message": r["message"],
                        "total": r["total"] or source_count or completed,
                        "completed": completed,
                        "can_resume": can_resume,
                        "error": r["error"],
                        "last_position_ms": int(r["last_position_ms"] or 0),
                        "created_at": r["created_at"],
                        "updated_at": r["updated_at"],
                    }
                )
            return summaries

    def delete_job(self, job_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM jobs WHERE job_id = ?", (job_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def update_playback_position(self, job_id: str, position_ms: int) -> bool:
        pos = max(0, int(position_ms))
        with self._lock:
            cur = self._conn.execute(
                "UPDATE jobs SET last_position_ms = ? WHERE job_id = ?",
                (pos, job_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def update_file_name(self, job_id: str, file_name: str) -> bool:
        cleaned = file_name.strip()
        if not cleaned:
            return False
        with self._lock:
            cur = self._conn.execute(
                "UPDATE jobs SET file_name = ? WHERE job_id = ?",
                (cleaned, job_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def update_cue(
        self,
        job_id: str,
        cue_index: int,
        *,
        zh: str | None = None,
        en: str | None = None,
        updated_at: float | None = None,
    ) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT cue_index, start_ms, end_ms, start_ts, end_ts, zh, en
                FROM cues
                WHERE job_id = ? AND cue_index = ?
                """,
                (job_id, cue_index),
            ).fetchone()
            if row is None:
                return self._update_archived_cue_locked(
                    job_id, cue_index, zh=zh, en=en, updated_at=updated_at
                )

            new_zh = row["zh"] if zh is None else zh
            new_en = row["en"] if en is None else en
            self._conn.execute(
                """
                UPDATE cues
                SET zh = ?, en = ?
                WHERE job_id = ? AND cue_index = ?
                """,
                (new_zh, new_en, job_id, cue_index),
            )
            if updated_at is not None:
                self._conn.execute(
                    "UPDATE jobs SET updated_at = ? WHERE job_id = ?",
                    (updated_at, job_id),
                )
            self._conn.commit()
            return {
                "index": row["cue_index"],
                "start_ms": row["start_ms"],
                "end_ms": row["end_ms"],
                "start": row["start_ts"],
                "end": row["end_ts"],
                "zh": new_zh,
                "en": new_en,
            }

    def _update_archived_cue_locked(
        self,
        job_id: str,
        cue_index: int,
        *,
        zh: str | None,
        en: str | None,
        updated_at: float | None,
    ) -> dict[str, Any] | None:
        """已封存任務的單句編輯：讀整包、改一句、寫回整包（呼叫端已持有鎖）。"""
        archived = self._read_archive_locked(job_id)
        if archived is None:
            return None
        sources, cues = archived
        target: dict[str, Any] | None = None
        for cue in cues:
            if int(cue.get("index", 0)) == cue_index:
                if zh is not None:
                    cue["zh"] = zh
                if en is not None:
                    cue["en"] = en
                target = dict(cue)
                break
        if target is None:
            return None
        try:
            self._write_archive_locked(job_id, sources, cues)
            if updated_at is not None:
                self._conn.execute(
                    "UPDATE jobs SET updated_at = ? WHERE job_id = ?",
                    (updated_at, job_id),
                )
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        return target

    def list_glossary(self) -> list[dict[str, str]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT term, translation FROM glossary ORDER BY term COLLATE NOCASE ASC"
            ).fetchall()
            return [
                {"source": r["term"], "target": r["translation"]} for r in rows
            ]

    def replace_glossary(
        self, entries: list[dict[str, str]], *, updated_at: float = 0.0
    ) -> list[dict[str, str]]:
        cleaned: list[tuple[str, str, float]] = []
        seen: set[str] = set()
        for item in entries:
            src = str(item.get("source", "")).strip()
            tgt = str(item.get("target", "")).strip()
            if not src or not tgt:
                continue
            key = src.lower()
            if key in seen:
                continue
            seen.add(key)
            cleaned.append((src, tgt, updated_at))

        with self._lock:
            self._conn.execute("DELETE FROM glossary")
            if cleaned:
                self._conn.executemany(
                    "INSERT INTO glossary (term, translation, updated_at) VALUES (?, ?, ?)",
                    cleaned,
                )
            self._conn.commit()
        return self.list_glossary()

    def has_job(self, job_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
            return row is not None

    def get_job_summary(self, job_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT job_id, summary_md, chapters_json, backend_name, model_name, created_at, updated_at
                FROM job_summaries
                WHERE job_id = ?
                """,
                (job_id,),
            ).fetchone()
        if not row:
            return None
        try:
            chapters = json.loads(row["chapters_json"] or "[]")
        except Exception:
            chapters = []
        return {
            "job_id": row["job_id"],
            "summary_md": row["summary_md"],
            "chapters": chapters if isinstance(chapters, list) else [],
            "backend_name": row["backend_name"],
            "model_name": row["model_name"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def upsert_job_summary(
        self,
        *,
        job_id: str,
        summary_md: str,
        chapters: list[dict],
        backend_name: str,
        model_name: str,
    ) -> dict:
        now = time.time()
        chapters_json = json.dumps(chapters, ensure_ascii=False)
        with self._lock:
            existing = self._conn.execute(
                "SELECT created_at FROM job_summaries WHERE job_id = ?",
                (job_id,),
            ).fetchone()
            created_at = float(existing["created_at"]) if existing else now
            self._conn.execute(
                """
                INSERT INTO job_summaries (
                    job_id, summary_md, chapters_json, backend_name, model_name, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    summary_md = excluded.summary_md,
                    chapters_json = excluded.chapters_json,
                    backend_name = excluded.backend_name,
                    model_name = excluded.model_name,
                    updated_at = excluded.updated_at
                """,
                (
                    job_id,
                    summary_md,
                    chapters_json,
                    backend_name,
                    model_name,
                    created_at,
                    now,
                ),
            )
            self._conn.commit()
        return self.get_job_summary(job_id) or {
            "job_id": job_id,
            "summary_md": summary_md,
            "chapters": chapters,
            "backend_name": backend_name,
            "model_name": model_name,
            "created_at": created_at,
            "updated_at": now,
        }

    @staticmethod
    def _row_to_queue_item(row: sqlite3.Row) -> dict:
        return {
            "item_id": row["item_id"],
            "batch_id": row["batch_id"],
            "position": row["position"],
            "kind": row["kind"],
            "source_value": row["source_value"],
            "title": row["title"],
            "source_lang": row["source_lang"],
            "target_lang": row["target_lang"],
            "status": row["status"],
            "job_id": row["job_id"],
            "error": row["error"],
            "summary_status": row["summary_status"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def add_queue_items(self, items: list[dict]) -> list[dict]:
        if not items:
            return []
        now = time.time()
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(position), 0) AS max_pos FROM queue_items"
            ).fetchone()
            next_pos = int(row["max_pos"] or 0) + 1
            rows_to_insert = []
            for idx, item in enumerate(items):
                rows_to_insert.append(
                    (
                        item["item_id"],
                        item["batch_id"],
                        next_pos + idx,
                        item["kind"],
                        item["source_value"],
                        item.get("title") or "",
                        item.get("source_lang") or "en",
                        item.get("target_lang") or "zh-TW",
                        item.get("status") or "pending",
                        item.get("job_id"),
                        item.get("error"),
                        item.get("summary_status") or "",
                        float(item.get("created_at") or now),
                        float(item.get("updated_at") or now),
                    )
                )
            self._conn.executemany(
                """
                INSERT INTO queue_items (
                    item_id, batch_id, position, kind, source_value, title,
                    source_lang, target_lang, status, job_id, error, summary_status,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows_to_insert,
            )
            self._conn.commit()
            ids = [r[0] for r in rows_to_insert]
            placeholders = ",".join("?" for _ in ids)
            created_rows = self._conn.execute(
                f"SELECT * FROM queue_items WHERE item_id IN ({placeholders}) ORDER BY position ASC",
                ids,
            ).fetchall()
        return [self._row_to_queue_item(r) for r in created_rows]

    def list_queue_items(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM queue_items ORDER BY position ASC, created_at ASC"
            ).fetchall()
        return [self._row_to_queue_item(r) for r in rows]

    def get_queue_item(self, item_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM queue_items WHERE item_id = ?", (item_id,)
            ).fetchone()
        return self._row_to_queue_item(row) if row else None

    def get_queue_item_by_job(self, job_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM queue_items WHERE job_id = ?", (job_id,)
            ).fetchone()
        return self._row_to_queue_item(row) if row else None

    def update_queue_item(self, item_id: str, **fields: Any) -> dict | None:
        allowed = {"status", "job_id", "error", "title", "position", "summary_status"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return self.get_queue_item(item_id)
        updates["updated_at"] = time.time()
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        values = list(updates.values()) + [item_id]
        with self._lock:
            self._conn.execute(
                f"UPDATE queue_items SET {set_clause} WHERE item_id = ?",
                values,
            )
            self._conn.commit()
        return self.get_queue_item(item_id)

    def reset_running_queue_items(self) -> int:
        now = time.time()
        with self._lock:
            cur = self._conn.execute(
                """
                UPDATE queue_items
                SET status = 'pending', updated_at = ?
                WHERE status = 'running'
                """,
                (now,),
            )
            self._conn.commit()
            return cur.rowcount

    def get_next_pending_queue_item(self) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM queue_items
                WHERE status = 'pending'
                ORDER BY position ASC, created_at ASC
                LIMIT 1
                """
            ).fetchone()
        return self._row_to_queue_item(row) if row else None

    def reorder_pending_queue_items(self, item_ids: list[str]) -> list[dict]:
        now = time.time()
        with self._lock:
            rows = self._conn.execute(
                "SELECT item_id FROM queue_items WHERE status = 'pending' ORDER BY position ASC, created_at ASC"
            ).fetchall()
            existing_ids = [r["item_id"] for r in rows]
            ordered = [i for i in item_ids if i in existing_ids]
            for i in existing_ids:
                if i not in ordered:
                    ordered.append(i)
            for idx, item_id in enumerate(ordered, start=1):
                self._conn.execute(
                    "UPDATE queue_items SET position = ?, updated_at = ? WHERE item_id = ?",
                    (idx, now, item_id),
                )
            self._conn.commit()
        return self.list_queue_items()

    def delete_queue_item(self, item_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM queue_items WHERE item_id = ?", (item_id,)
            )
            self._conn.commit()
            return cur.rowcount > 0

    def clear_completed_queue_items(self) -> int:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM queue_items WHERE status IN ('done', 'cancelled', 'error')"
            )
            self._conn.commit()
            return cur.rowcount

    def migrate_from_json_dir(self, cache_dir: Path) -> int:
        """自動將舊版 .jobs_cache/*.json 匯入 SQLite（已存在的 job_id 會跳過）。"""
        if not cache_dir.is_dir():
            return 0

        migrated = 0
        for path in sorted(cache_dir.glob("*.json"), key=lambda p: p.stat().st_mtime):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                job_id = data.get("job_id")
                if not job_id or self.has_job(job_id):
                    continue

                cues = data.get("cues", [])
                source_entries = data.get("source_entries", [])
                status = data.get("status", "done")
                message = data.get("message", "")
                if status == "running":
                    status = "cancelled"
                    message = f"後端曾重啟，已還原先前翻譯的 {len(cues)} 句"

                media_path = data.get("media_path")
                if not media_path:
                    for candidate in cache_dir.glob(f"{job_id}.*"):
                        if candidate.suffix != ".json":
                            media_path = str(candidate)
                            break

                self.upsert_job(
                    job_id=job_id,
                    kind=data.get("kind", "srt"),
                    source_label=data.get("source_label", ""),
                    video_url=data.get("video_url"),
                    media_path=media_path,
                    remote_stream_url=data.get("remote_stream_url"),
                    remote_headers=data.get("remote_headers") or {},
                    remote_is_hls=bool(data.get("remote_is_hls", False)),
                    source_lang=data.get("source_lang", "en"),
                    target_lang=data.get("target_lang", "zh-TW"),
                    status=status,
                    stage=data.get("stage", status),
                    message=message,
                    total=data.get("total"),
                    error=data.get("error"),
                    created_at=float(data.get("created_at", path.stat().st_mtime)),
                    updated_at=float(data.get("updated_at", path.stat().st_mtime)),
                    source_entries=source_entries,
                )
                self.replace_cues(job_id, cues)
                migrated += 1
            except Exception:
                logger.warning("從 JSON 遷移任務失敗：%s", path, exc_info=True)

        if migrated:
            logger.info("已自動將 %d 筆舊版快取任務遷移至 SQLite (%s)", migrated, self._db_path)
        return migrated
