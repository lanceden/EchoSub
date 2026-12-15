# 翻譯模型實測比較

> 實測日期：2026-12-12｜EchoSub v0.8.1（含 `fix/ollama-hymt-and-thinking` 修正）

想在沒有高階顯卡的電腦上用 EchoSub，該選哪一顆翻譯模型？本文用同一部影片的字幕，比較本機 Transformers、本機 Ollama 與自架 OpenAI 相容伺服器上的幾顆模型，記錄速度與譯文品質。

## TL;DR：建議

| 你的環境 | 建議模型 | 怎麼設定 |
| --- | --- | --- |
| **低階顯卡／無獨顯／想省空間（首選）** | **Ollama `ali6parmak/hy-mt1.5:1.8b`**（1.1 GB） | `ollama pull ali6parmak/hy-mt1.5:1.8b` → 設定選「OpenAI / Ollama 相容 API」，Base URL `http://localhost:11434/v1`、API Key `ollama`、模型填 `ali6parmak/hy-mt1.5:1.8b` |
| 8 GB 以上 VRAM，想要用字精簡 | Ollama `qwen3:8b`（5.2 GB） | 同上，模型填 `qwen3:8b`，並**勾選「關閉模型思考」** |
| 有 8 GB 獨顯、不想裝 Ollama | 本機 `tencent/HY-MT1.5-1.8B`（預設，約 3.6 GB） | 桌面版先在「設定」→「選用元件」安裝執行程式，再選「本機離線模型」（首次使用會下載權重） |
| 有自架伺服器或雲端 API | 通用大模型（如 Qwen3 系列、Claude、Gemini） | 品質最好，速度取決於伺服器負載 |

**不推薦**：Ollama `translategemma:4b`。它能正常運作，但檔案是 HY-MT 1.8B 的三倍大（3.3 GB），口語句子的誤譯也比較多。

## 測試方式

- **測試影片**：<https://www.youtube.com/watch?v=peU23nKPHG0>（英文字幕，經 EchoSub 合併成 **12 句**對白，約 2 分鐘）
- **流程**：與實際翻譯任務相同。後端抓 YouTube 字幕，逐句呼叫 `safe_translate()`，帶前一句與後一句當上下文，最後經 OpenCC（`s2twp`）轉成台灣繁體。
- **計時**：先翻一句熱身（不計入），再依序翻 12 句，記錄每句耗時。
- **硬體**：NVIDIA GeForce RTX 5070 Ti Laptop GPU（12 GB VRAM）、Windows 11。Ollama 與本機模型都跑在這張卡上。
- **限制**：樣本只有 12 句戲劇對白，不是技術講座；品質為人工判讀，僅供挑選模型時參考。

## 速度

| 模型 | 執行方式 | 平均／句 | 中位數 | 最慢 | 冷啟動 |
| --- | --- | --- | --- | --- | --- |
| **HY-MT1.5-1.8B（Ollama 社群量化版）** | Ollama | **0.09 s** | 0.08 s | 0.14 s | 首句約 1.8 s（模型已在磁碟）；首次載入約 40 s |
| TranslateGemma 4B | Ollama | 0.17 s | 0.17 s | 0.26 s | 首句約 27 s |
| Qwen3 8B（關閉思考） | Ollama | 0.21 s | 0.19 s | 0.43 s | 首句約 0.7 s（已熱機） |
| Qwen3.8-Flash-Next（Q4_K_XL） | 自架 OpenAI 相容伺服器（區網 Mac） | 0.34 s | 0.32 s | 0.86 s | — |
| HY-MT1.5-1.8B（bfloat16） | 本機 Transformers | 0.53 s | 0.49 s | 1.0 s | 載入權重約 40 s，首句約 2.9 s |

- 自架伺服器的速度取決於當下負載：同一天在伺服器忙碌時重跑，每句變成 8–28 秒，請求參數完全相同、輸出也只有個位數 token。上表取伺服器閒置時的數據。
- Ollama 版 HY-MT 比本機 Transformers 版快約 6 倍，因為 Ollama 跑的是量化過的 GGUF 模型。

## 譯文品質

完整 12 句請見文末附錄，這裡挑出最能看出差異的句子：

| 原文 | 自架 Qwen3.8-Flash | HY-MT 1.8B（Ollama） | Qwen3 8B（Ollama） | TranslateGemma 4B（Ollama） |
| --- | --- | --- | --- | --- |
| Leave him alone. | 別再纏著他了。 | 別去打擾他了。 | 別理他。 | 讓他自己。❌ |
| Someone has to. Then I'm going to stop you. | 總得有人做決定。那我就來阻止你。 | 總得有人來這麼做吧。那麼，我就阻止你繼續下去了。 | 有人必須做。**然後**我會阻止你。△ | 有人必須這麼做。**然後**我就要阻止你。△ |
| Did I say we were finished? | 我說我們結束了嗎？ | 我說過我們**完成**了嗎？△ | 我說我們結束了嗎？ | 我說過我們**還沒**結束嗎？❌ |
| All that power, and for what? | 擁有那麼強大的力量，卻為了什麼？ | 那麼強大的力量，究竟是為了什麼呢？ | 所有這些力量，為何而用？△ | 所有的力量，為了什麼？ |

（❌ 語意錯誤；△ 語意大致對但用詞不自然）

| 模型 | 評語 |
| --- | --- |
| 自架 Qwen3.8-Flash | 最自然、最精簡，幾乎沒有誤譯 |
| **HY-MT 1.8B** | 通順，偏囉嗦（常加「吧／呢」），少數用詞不精準，字幕完全可用 |
| Qwen3 8B | 精簡但偏直譯，"Then" 誤解為「然後」 |
| TranslateGemma 4B | 口語句誤譯較多，偶爾加上引號或用「您」 |

## 實測中發現並已修正的問題

這次實測找到兩個會讓 Ollama 使用者踩雷的問題，已在同一個 PR 修正：

1. **Ollama 跑 HY-MT 譯文錯位**：`openai` 後端原本一律送「Previous line / Next line」的通用提示。HY-MT 是翻譯專用模型，看不懂這種格式，會把上下文標籤一起翻出（例如「上一行：你將為此負責！」），而且常常翻到別句。修正後，模型名稱含 `hy-mt` 時會改用 HY-MT 官方的單句提示格式，12 句全部正確對齊，每句約 0.09 秒。
2. **「關閉模型思考」在 Ollama 上沒有作用**：原本送的是 `chat_template_kwargs.enable_thinking=false`，Ollama 會忽略這個參數。`qwen3:8b` 每句仍要先寫約 560 個 token 的思考內容，平均 **9.0 秒**一句。修正後，Base URL 是 Ollama（埠 `11434` 或網址含 `ollama`）時改送 `reasoning_effort: "none"`，降到 **0.21 秒**一句。

TranslateGemma 也是翻譯專用模型，但實測用通用提示並沒有錯位；改用它的官方提示格式後，速度與品質也沒有明顯差別，所以不需要特別處理。

## 附錄：完整譯文

| # | 原文 | 自架 Qwen3.8-Flash | 本機 HY-MT（Transformers） | HY-MT（Ollama） | Qwen3 8B（Ollama） | TranslateGemma 4B（Ollama） |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | You will answer for this! | 你必須為這件事負責！ | 你將為此負責！ | 你將為此負責！ | 你會為這件事負責！ | 你會為此負責！ |
| 2 | Did you do this? Answer me! Did you do this, Victor? | 是你做的嗎？回答我！是你做的嗎，維克多？ | 是你做的這件事嗎？請回答我！維克多，真的是你乾的嗎？ | 你真的做了這件事嗎？請回答我吧！維克托，你真的做了這件事嗎？ | 你做這件事了嗎？回答我！你做這件事了，維克多？ | 你做了這個嗎？回答我！你，維克多，做了這個嗎？ |
| 3 | There is a greater plan. A greater plan? | 有一個更大的計畫。更大的計畫？ | 有一個更偉大的計劃。一個更偉大的計劃啊？ | 有一個更偉大的計劃。一個更偉大的計劃？ | 有更大的計畫。更大的計畫？ | 有一個更大的計畫。 還有更大的計畫嗎？ |
| 4 | Those were people, Victor! You see the lives that were lost. | 那些人都是活生生的人，維多！你看那些逝去的生命。 | 那些都是人啊，維克多！你看到了那些失去的生命。 | 那些都是人啊，維克多！你看到了那些失去生命的人們的命運。 | 那些都是人，維克多！你看到那些失去的生命。 | 那是人啊，維克多！你看到了那些逝去的生命。 |
| 5 | I see the worlds that can still be saved. | 我看見的是那些仍然可以被拯救的世界。 | 我看到了那些仍然可以被拯救的世界。 | 我看到了那些仍然可以被拯救的世界。 | 我看到還能拯救的世界。 | 我能看到還有哪些世界可以拯救。 |
| 6 | You don't get to decide whose lives are worth sacrificing. | 你沒有資格決定誰的生命值得犧牲。 | 你無權決定誰的生命值得被犧牲。 | 你無權決定誰的生命值得被犧牲。 | 你無權決定誰的生命值得犧牲。 | 「你沒資格決定哪些生命可以犧牲。」 |
| 7 | Someone has to. Then I'm going to stop you. | 總得有人做決定。那我就來阻止你。 | 總得有人這麼做吧。那麼，我就阻止你吧。 | 總得有人來這麼做吧。那麼，我就阻止你繼續下去了。 | 有人必須做。然後我會阻止你。 | 有人必須這麼做。然後我就要阻止你。 |
| 8 | Leave him alone. | 別再纏著他了。 | 別管他了。 | 別去打擾他了。 | 別理他。 | 讓他自己。 |
| 9 | So, this is your true nature. | 所以，這才是你的本性。 | 所以，這就是你的真實本質。 | 所以，這就是你的真實本質。 | 所以，這就是你的本性。 | 所以，這就是你的本質。 |
| 10 | Not yet. | 還沒。 | 還不行。 | 還不行。 | 還未結束。 | 還沒。 |
| 11 | Did I say we were finished? | 我說我們結束了嗎？ | 我說過我們完成了嗎？ | 我說過我們完成了嗎？ | 我說我們結束了嗎？ | 我說過我們還沒結束嗎？ |
| 12 | All that power, and for what? | 擁有那麼強大的力量，卻為了什麼？ | 那麼強大的力量，究竟是為了什麼呢？ | 那麼強大的力量，究竟是為了什麼呢？ | 所有這些力量，為何而用？ | 所有的力量，為了什麼？ |

Ollama 版 HY-MT、Qwen3 8B 與 TranslateGemma 的譯文都來自修正後的程式碼（TranslateGemma 為通用提示的結果）。
