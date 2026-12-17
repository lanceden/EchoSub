# SRT 串流翻譯

## Sub-features

- 拖入或選擇 `.srt`／`.vtt`，逐字稿先顯示原文
- 串流翻譯成雙語，逐句出現
- 停止任務、繼續翻譯

## How to get to it (user POV)

把字幕檔拖進視窗；或按分頁「開啟 SRT / VTT」→「選擇 .srt / .vtt 檔」。接著按「串流翻譯成雙語」。

## Driving it with verify.mjs

```powershell
node $v drop .claude/skills/verify-echosub/fixtures/three-lines.srt
```

```powershell
node $v wait "已拖入字幕檔"
```

```powershell
node $v shot dropped
```

```powershell
node $v click "串流翻譯成雙語"
```

```powershell
node $v wait "翻譯完成"
```

```powershell
node $v shot translated
```

```powershell
node $v api "jobs?limit=5" jobs
```

通過條件：右側逐字稿 3 句，各有 `【假譯】` 與原文；該 job `status=done`、`completed=3`，`api jobs/<job_id>` 的 `cues` 與畫面一致。

停止與續譯：`up --llm-delay 4000` 後，翻譯中 `click "停止任務"`，再 `click "繼續翻譯"`（未實跑過）。

## Gotchas

- 拖放落點在上方來源列。視窗中央若是 YouTube iframe，拖在上面事件會被吃掉（helper 已處理，手動用 CDP 時要注意）。
- 「選擇 .srt / .vtt 檔」開原生對話框，無法驅動。
- 驗證環境固定用 `fast` 品質。高品質批次模式要求 4 句以上且回傳特定格式，假端點不支援。
- 拖入字幕後影片會卸下，播放區顯示「尚未配對影片」。「沿用剛才的影片」只在原本是使用者自己的影片時出現（示範影片不提供）。「選擇對應影片」開原生對話框，無法驅動。
