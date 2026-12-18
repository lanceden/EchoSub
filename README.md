# EchoSub

**English** | [繁體中文](./README.zh-TW.md)

**A local bilingual subtitle player & offline subtitle generator powered by Faster-Whisper, Ollama, OpenAI, and local LLMs.**

[![Latest Release](https://img.shields.io/github/v/release/lanceden/EchoSub?display_name=tag&label=Download)](https://github.com/lanceden/EchoSub/releases)
[![CI](https://github.com/lanceden/EchoSub/actions/workflows/ci.yml/badge.svg)](https://github.com/lanceden/EchoSub/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](./LICENSE)
[![Platform](https://img.shields.io/badge/Desktop-Windows_Portable-0078D6)](#quick-start)

![EchoSub Demo](./docs/demo.gif)

Drop a local video or paste a YouTube URL to get a clickable, searchable bilingual transcript and real-time translated subtitles — all running locally on your machine.

- **Faster-Whisper GUI & Offline STT** — transcribe local videos/audio (`.mp4`, `.mkv`, `.webm`, `.mov`, `.mp3`, `.wav`) or uncaptioned YouTube videos locally with `faster-whisper`, with optional NVIDIA CUDA acceleration.
- **Ollama, Local LLM & Cloud Translation** — stream sentence-by-sentence translations using **Ollama** (e.g. `hy-mt1.5:1.8b`), local **Hugging Face** models (`tencent/HY-MT1.5-1.8B`), **OpenAI**, **Anthropic Claude**, or **Google Gemini** — hot-swappable in the GUI without restarting.
- **Interactive Bilingual Video Player** — click any transcript line to seek, search across both languages, drag/resize the subtitle overlay, use A-B loop, re-translate a whole transcript after switching models (no re-transcription), and export `.srt`, styled bilingual `.ass`, or AI-generated Markdown chapter notes.
- **Zero-Setup Electron Desktop App** — portable Windows build bundles Python & FFmpeg (no terminal, no manual Python install), plays local files directly from disk with zero upload, supports batch queues, and persists progress in SQLite with resume-from-checkpoint.
- **Web App & Browser Extension** — also ships a Next.js web player (with built-in Demo mode) and a zero-build Chrome/Edge extension to overlay bilingual subtitles directly on YouTube, Bilibili, and other video sites.

> **Guides & Benchmarks**
> - **[Model Benchmark (docs/MODEL_BENCHMARK.md)](./docs/MODEL_BENCHMARK.md)** — speed & quality benchmarks across local models, Ollama, and self-hosted servers (including low-VRAM GPU picks).
> - **[User Guide (docs/USER_GUIDE.md)](./docs/USER_GUIDE.md)** — full feature walkthrough (繁體中文, also accessible in-app).

---

## Quick Start

### 1. Desktop App (Recommended — No Python Required)

1. Download `EchoSub-Desktop-win-x64-*.zip` from **[Releases](https://github.com/lanceden/EchoSub/releases)**.
2. Unzip and double-click `EchoSub.exe`. Python, FFmpeg, and core dependencies are bundled — no command line needed.
3. *(Optional)* Have an NVIDIA GPU? Open **Settings → Optional Components** in the app to install **Whisper GPU Acceleration** (~527 MB) or **Offline Local Translation** (~2.7 GB, includes CUDA).

> Third-party notices and licenses for bundled components are listed in [THIRD_PARTY_NOTICES.md](./THIRD_PARTY_NOTICES.md).

### 2. Run from Source (Desktop or Web)

Requires **Node.js 22+**, **pnpm 11**, and **Python 3.11+** (`ffmpeg` is provided via `imageio-ffmpeg`).

```bash
# Backend dependencies
cd echosub-api
python -m pip install -r requirements.txt
cp .env.example .env

# Frontend workspace dependencies (run once at repo root)
cd ..
pnpm install
```

Start the app from the repository root:

```bash
# Electron desktop app (dev mode with hot reload)
pnpm desktop:dev

# Or run Web UI (Next.js) + FastAPI backend together
pnpm all

# Pack portable Windows executable -> echosub-desktop/release/win-unpacked/EchoSub.exe
pnpm desktop:pack
```

> Want to preview the UI without installing Python? Run `pnpm ui:dev` to launch the Next.js web app in interactive **Demo mode**.

### 3. Browser Extension (Chrome / Edge, Optional)

Overlay bilingual subtitles directly on YouTube, Bilibili, or other video pages while EchoSub Desktop (or `echosub-api`) is running:

1. Open `chrome://extensions/` (or `edge://extensions/`) and enable **Developer mode**.
2. Click **Load unpacked** and select the `echosub-extension/` directory.
3. Open any video page, click the **EchoSub** icon, and start streaming bilingual subtitles on top of the player.

---

## Translation Backends & Performance

Switch backends anytime from the in-app **Settings** panel (no restart required; API keys are saved per provider):

![Translation Engine & API Settings](./docs/settings.png)

| Backend | Best For | Example Model / Setup |
| --- | --- | --- |
| **Ollama** (`openai` compatible) | Low-VRAM GPUs & fast local translation | `ollama pull ali6parmak/hy-mt1.5:1.8b` (~1.1 GB, ~0.1s/cue) |
| **Local Hugging Face** | Fully offline without external servers | `tencent/HY-MT1.5-1.8B` (default, ~3.6 GB, no HF token required) |
| **OpenAI API** | Cloud speed & accuracy | `gpt-4o-mini` or any OpenAI-compatible endpoint |
| **Anthropic Claude** | Nuanced technical / long-form translation | `claude-haiku-4-5` |
| **Google Gemini** | Fast multilingual cloud translation | `gemini-2.5-flash` |

### Local GPU Benchmark (`RTX 5070 Ti Laptop 12 GB`, Windows 11, CUDA)

| Component | Disk Size | VRAM Usage | Cold / First-Cue Latency | Throughput |
| --- | --- | --- | --- | --- |
| Translation `tencent/HY-MT1.5-1.8B` (`bfloat16`) | ~3.6 GB | ~4.0 GB | **1.66 s** first cue (warm) | **1.21 s / cue** (~0.82 cues/s) |
| STT `faster-whisper large-v3-turbo` (`float16`) | ~1.6 GB | **2.1–2.3 GB** (lazy-loaded) | **3.83 s** cold load | **19.1× real-time** (43s audio in 2.25s) |

Only using Ollama, OpenAI, Claude, or Gemini? You don't need `torch` or `transformers`. See [docs/MODEL_BENCHMARK.md](./docs/MODEL_BENCHMARK.md) for full comparisons.

---

## Project Structure

| Directory | Stack | Purpose |
| --- | --- | --- |
| `echosub-api/` | Python 3.11+, FastAPI, SQLite, `faster-whisper`, `transformers` | Local backend: YouTube/yt-dlp extraction, Whisper STT, streaming NDJSON translation, batch queue, AI notes, resume |
| `packages/echosub-shared/` | TypeScript, React 19 | Shared subtitle parsers (`.srt`/`.vtt`/`.ass`), Markdown exporter, and UI components (`@echosub/shared`) |
| `echosub-desktop/` | Electron 35, Vite 7, React 19, Tailwind 4 | Desktop app (primary): auto-manages backend, zero-upload local playback, SQLite history drawer |
| `echosub-ui/` | Next.js 16, React 19, Tailwind 4 | Web player & interactive transcript UI (includes offline Demo mode) |
| `echosub-extension/` | Manifest V3 (Vanilla JS) | Zero-build Chrome/Edge extension for in-page bilingual subtitle overlays |
| `docs/` | Markdown & media | User guide, model benchmarks, architecture specs, and previews |

---

<details>
<summary><strong>Backend API, Resume Architecture & Manual Env Configuration</strong></summary>

### Environment Variables (`echosub-api/.env`)

```env
# 1. Local model (default, no gated access required)
TRANSLATOR_BACKEND=local
LOCAL_MODEL_ID=tencent/HY-MT1.5-1.8B

# 2. Ollama or OpenAI-compatible endpoint
# TRANSLATOR_BACKEND=openai
# OPENAI_BASE_URL=http://localhost:11434/v1
# OPENAI_API_KEY=ollama
# OPENAI_MODEL=ali6parmak/hy-mt1.5:1.8b

# 3. Anthropic Claude API
# TRANSLATOR_BACKEND=anthropic
# ANTHROPIC_BASE_URL=https://api.anthropic.com
# ANTHROPIC_API_KEY=sk-ant-...
# ANTHROPIC_MODEL=claude-haiku-4-5

# 4. Google Gemini API
# TRANSLATOR_BACKEND=gemini
# GEMINI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
# GEMINI_API_KEY=AIza...
# GEMINI_MODEL=gemini-2.5-flash
```

### Key Backend Endpoints

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/health` | Service status, active translation & Whisper model (`app: "echosub"`) |
| `GET` / `POST` | `/settings` | Read (masked keys) or hot-reload translation & Whisper settings |
| `GET` | `/jobs`, `/jobs/{id}`, `/jobs/{id}/stream` | SQLite history, snapshots, and NDJSON streaming (`?from_index=N`) |
| `POST` | `/jobs/{id}/resume` | Resume interrupted/cancelled jobs from the last translated cue |
| `POST` | `/youtube/translate_stream` | Fetch YouTube captions (or fallback to Whisper) and stream bilingual cues |
| `POST` | `/media/transcribe_path_stream` | Desktop zero-upload local file Whisper + streaming translation |
| `POST` | `/media/transcribe_stream` | Web file upload Whisper + streaming translation |
| `POST` | `/translate_srt` / `/translate_srt_stream` | Translate `.srt` / `.vtt` files (JSON or streaming bilingual SRT) |
| `GET` / `POST` | `/jobs/{id}/summary` | Generate and persist AI chapter outlines & Markdown notes |
| `GET` / `POST` / `DELETE` | `/queue/*` | Batch playlist / multi-file scheduling (interactive playback prioritized) |

### Resume-from-Checkpoint (SQLite)

- Source cues (`source_entries`) are persisted immediately after caption extraction or Whisper transcription, and each translated cue is saved incrementally.
- If a job is cancelled or the backend restarts, re-submitting the same URL/file or calling `POST /jobs/{id}/resume` replays completed cues and continues without re-running Whisper or re-translating finished lines.
- Completed jobs are archived as compressed JSON in `job_archives` to keep history startup fast.

</details>

## Using in Claude Code, Codex, and Antigravity (Agent Skills)

EchoSub ships a cross-platform plugin under `plugins/echosub/` (`echosub-fast` and `echosub-high`) compatible with **Claude Code**, **Antigravity (AGY)**, and **Codex**:

- **Three translation sources**: use EchoSub's local model, cloud API (OpenAI / Anthropic / Gemini / Ollama), or let the active chat agent translate directly while EchoSub/script locks timestamps and validates cue indices.
- **One-click install & sync**: open EchoSub Desktop **Settings → AI 代理技能** to install or update skills for Antigravity (`~/.gemini/config/plugins/echosub`), Claude Code (`~/.claude/plugins/echosub`), and Codex (`~/.agents/skills/`).
- **Without EchoSub**: local `.srt`/`.vtt` files (or local videos with a sibling `.srt`/`.vtt`) can still be translated directly by the agent; note that this bypasses EchoSub's subtitle pipeline, so translation quality depends directly on the agent's output.

## Testing & Verification

Backend unit & API tests live in `echosub-api/tests/` and run in CI without requiring GPU or model downloads:

```bash
cd echosub-api
python -m pip install -r requirements-dev.txt
pytest
```

Or run full monorepo verification from the root:

```bash
pnpm verify
```

## License

Licensed under the [Apache License 2.0](./LICENSE).
