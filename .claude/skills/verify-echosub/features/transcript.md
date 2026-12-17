# 雙語逐字稿

## Sub-features

- 關鍵字搜尋
- 編輯單句並儲存
- AI 重翻單句
- 點句子跳轉、跟隨播放

## How to get to it (user POV)

右側逐字稿欄（標題顯示「共：N 句」），需先有字幕（完成一次翻譯，或從歷史紀錄載入）。

## Driving it with verify.mjs

搜尋（通過條件：清單只剩含 `zebra` 的一句）：

```powershell
node $v fill "搜尋中文或英文關鍵字" "zebra"
```

編輯第一句：

```powershell
node $v click "編輯這一句" --nth 1
```

```powershell
node $v eval "const t=document.querySelector('textarea'); t.focus(); t.select(); t.value"
```

```powershell
node $v type "人工修正譯文"
```

```powershell
node $v click "儲存 (Ctrl+Enter)"
```

```powershell
node $v api jobs/<job_id> edited
```

通過條件：`eval` 印出的是第一句的舊譯文；儲存後畫面與 API 回傳中 `index` 為 1 的那一句 `zh` 是新內容。

重翻：`node $v click "使用目前模型與詞彙表重翻這一句" --nth 1`（未實跑過）。

## Gotchas

- 編輯中的狀態不會隨字幕來源切換而清除：開著編輯框切到別的任務，編輯框仍掛在相同編號的句子上，且保留舊草稿（2026-12-17 實測）。驗證編輯前先按「取消」或重新 `up`，並用 API 確認改到的是哪一句。
- 只有從任務載入的字幕才會寫回後端；單純拖入、尚未翻譯的字幕編輯只存在畫面上。
