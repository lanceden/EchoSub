# 歷史紀錄

## Sub-features

- 抽屜清單與搜尋
- 左側「最近紀錄」
- 載入任務、刪除紀錄、續譯未完成任務

## How to get to it (user POV)

左側導覽「歷史紀錄」，或點「最近紀錄」裡的項目。

## Driving it with verify.mjs

先依 [srt-translation.md](srt-translation.md) 完成一次翻譯。

```powershell
node $v click "歷史紀錄"
```

```powershell
node $v shot history
```

```powershell
node $v click "載入此影片與雙語字幕"
```

通過條件：抽屜列出 `three-lines.srt`、「已完成 · 3 句」；載入後逐字稿回到 3 句雙語。要從非此任務的狀態驗證載入，先 `click "載入範例"` 再 `click "three-lines.srt"`。

刪除：`click "從 SQLite 刪除此紀錄"`，再用 `api "jobs?limit=5"` 確認（未實跑過）。

## Gotchas

- 翻譯剛完成時，左側「最近紀錄」仍顯示「尚無已完成的翻譯紀錄」，打開一次抽屜後才出現（2026-12-17 實測）。驗證清單前先開抽屜。
- 抽屜裡有多筆紀錄時，「載入此影片與雙語字幕」會符合多個，用 `--nth N` 指定第幾列（由上而下，從 1 起算）。
