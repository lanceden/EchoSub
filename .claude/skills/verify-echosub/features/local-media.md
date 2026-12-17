# 本地影音＋同名字幕

## Sub-features

- 用 EchoSub 開啟影音檔，自動套用同目錄字幕
- 本機媒體播放、上一句／下一句跳轉

## How to get to it (user POV)

在檔案總管用 EchoSub 開啟影片；或「本地影片 / 音檔」分頁 →「僅載入影片（自動找同目錄字幕）」。

## Driving it with verify.mjs

```powershell
node $v media
```

```powershell
node $v open <上一步印出的 clip.wav 路徑>
```

```powershell
node $v wait "自動套用同目錄字幕"
```

```powershell
node $v eval "(()=>{const v=document.querySelector('video');return {readyState:v.readyState,duration:v.duration,error:v.error&&v.error.code,time:v.currentTime}})()"
```

```powershell
node $v click "下一句"
```

通過條件：`readyState=4`、`duration=10`、`error` 為空，逐字稿 3 句；按「下一句」後 `currentTime` 前進到下一句起點（從開頭按是 4）。

## Gotchas

- 沒有同名 `.srt` 會啟動 Whisper，helper 拒絕。拖放影音檔即使有 `.srt` 也會啟動 Whisper，同樣拒絕。
- 這條路不建立後端任務，沒有 `job_id` 可查；證據是播放器狀態與截圖。
- 影片轉碼（FFmpeg 相容串流）不在 WAV 樣本涵蓋範圍。
