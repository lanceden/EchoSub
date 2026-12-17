# 線上影片網址翻譯

## Sub-features

- 抓平台字幕並翻譯
- 僅播放
- 沒字幕時改用 Whisper

## How to get to it (user POV)

分頁「線上影片網址」，貼網址 →「抓字幕並翻譯」或「僅播放」。

## Driving it with verify.mjs

```powershell
node $v fill "貼上 YouTube" "<有字幕的影片網址>"
```

```powershell
node $v click "抓字幕並翻譯"
```

```powershell
node $v wait "翻譯完成" 180
```

通過條件：逐字稿有雙語句子，該 job `status=done`。整段尚未實跑。

## Gotchas

- 依賴外部網站，失敗先分辨是網路／平台限制還是程式問題。
- 影片沒有字幕時會走 Whisper，在離線設定下會失敗，不代表翻譯壞掉。挑確定有字幕的影片。
