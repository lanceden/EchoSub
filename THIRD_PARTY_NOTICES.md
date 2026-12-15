# 第三方元件授權聲明

EchoSub 本身以 [Apache License 2.0](./LICENSE) 授權。Windows 發佈版另外隨附以下第三方元件，各自適用其授權條款。完整清單以發佈版 `resources/python/Lib/site-packages/*.dist-info` 內的授權檔案為準。

## 隨附於發佈版

| 元件 | 用途 | 授權 | 原始碼 |
| --- | --- | --- | --- |
| Python 3.12（python-build-standalone） | 執行後端 | Python Software Foundation License | <https://github.com/astral-sh/python-build-standalone> |
| FFmpeg 9.0.2（由 imageio-ffmpeg 隨附的 gyan.dev essentials 版本） | 轉碼播放、合併影音軌 | GPL v3（含 libx264 等 GPL 元件） | <https://github.com/FFmpeg/FFmpeg/tree/n9.0.2>；建置設定見 <https://www.gyan.dev/ffmpeg/builds/> |
| PyAV（內含 FFmpeg 函式庫） | 讀取音訊供語音辨識 | PyAV 為 BSD-3-Clause；內含的 FFmpeg 函式庫為 GPL | <https://github.com/PyAV-Org/PyAV> |
| CTranslate2、faster-whisper | 語音辨識 | MIT | <https://github.com/OpenNMT/CTranslate2>、<https://github.com/SYSTRAN/faster-whisper> |
| yt-dlp | 下載影片與字幕 | Unlicense | <https://github.com/yt-dlp/yt-dlp> |
| Microsoft Visual C++ 執行階段（msvc-runtime） | 執行階段函式庫 | Microsoft Visual C++ Redistributable 授權 | 不適用 |

FFmpeg 以獨立程式的形式隨附並由 EchoSub 呼叫執行。GPL v3 全文見 [licenses/GPL-3.0.txt](./licenses/GPL-3.0.txt)，對應版本的原始碼可從上述連結取得。更新 `imageio-ffmpeg` 時，請同步更新此處的 FFmpeg 版本與連結。

## 使用者選擇安裝時才下載

在「設定」→「選用元件」安裝時，才會從 PyPI 與 PyTorch 官方套件庫下載：

| 元件 | 授權 |
| --- | --- |
| NVIDIA cuBLAS（nvidia-cublas-cu12）、PyTorch 隨附的 CUDA 函式庫 | NVIDIA Software License Agreement |
| PyTorch | BSD-3-Clause |
| Transformers、Accelerate | Apache License 2.0 |

翻譯與語音辨識模型的權重於首次使用時從 Hugging Face 下載，適用各模型頁面所載的授權。
