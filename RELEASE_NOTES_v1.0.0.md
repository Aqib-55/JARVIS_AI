# Proposed Release: JARVIS AI v1.0.0 (Windows x64)

> **Draft Status — Awaiting Owner Approval & Artifact Download Verification:**  
> Do not tag `v1.0.0` or publish publicly until the compiled `JARVIS_AI-Windows-x64.zip` from GitHub Actions has been downloaded locally, verified against its SHA-256 checksum, and tested end-to-end inside `C:\JARVIS_RELEASE_TEST`.

---

## Release Title
`JARVIS AI v1.0.0 — Local Windows AI Assistant (PySide6 Desktop + Ollama + Offline Voice)`

---

## Release Description & Feature Summary
JARVIS AI v1.0.0 marks the first fully local, offline-capable desktop release for Windows 10/11 (64-bit), migrating reasoning away from cloud APIs to **Ollama (`qwen3.5:4b`)** and adding a native **PySide6 (Qt 6)** desktop frontend alongside the preserved CLI.

### Highlights
- **Native Windows Desktop Interface (`PySide6 6.12.0`):** Dark futuristic UI (`Overview`, `Chat`, `Tools`, `Memory`, `Settings`), non-blocking streaming responses, Markdown/code rendering with copy button, live tool execution cards, and an animated circular voice-state visualizer.
- **100% Local AI Reasoning:** Local `OllamaProvider` with native structured tool calling, streaming text deltas, and `LOCAL_AI_ONLY=true` loopback enforcement (`http://127.0.0.1:11434`).
- **26 Sandboxed Tools Across 4 Categories:** File management, system automation, productivity, and development helpers behind a strict 4-tier permission engine (`LEVEL_0` to `LEVEL_3`), modal GUI confirmation dialog, and instant **Emergency Stop** toggle.
- **Persistent SQLite Memory:** Local facts, preferences, conversation sessions, and task audit logs stored persistently under `%LOCALAPPDATA%\JARVIS_AI\data\jarvis.db`.
- **Local Voice Pipeline:** `Faster-Whisper` CPU INT8 STT, `Piper` neural TTS, `Silero VAD`, and `openWakeWord` `"Hey JARVIS"` hands-free activation.

---

## External Prerequisites (Not Bundled in ZIP)
Because local AI weights are multi-gigabyte binaries, the ZIP distribution bundles only the compiled desktop runtime and Qt libraries. Before launching full AI and voice features, users must separately install:
1. **[Ollama for Windows](https://ollama.com)** with `ollama pull qwen3.5:4b`.
2. **Local voice models** placed in `%LOCALAPPDATA%\JARVIS_AI\models\` (`faster-whisper-base`, `en_GB-alan-medium.onnx*`, and openWakeWord `.onnx` files; optional if using text chat only).
3. **Microsoft Visual C++ Redistributable (x64)** if not already present on Windows.

---

## Installation Instructions
1. Download `JARVIS_AI-Windows-x64.zip` from the release assets (or GitHub Actions `JARVIS_AI-Windows-x64` artifact).
2. Verify SHA-256:
   ```powershell
   Get-FileHash .\JARVIS_AI-Windows-x64.zip -Algorithm SHA256
   ```
3. Extract the entire ZIP archive to a permanent folder (e.g., `C:\Apps\JARVIS_AI\`).
4. Install Ollama and pull `qwen3.5:4b`.
5. Launch `desktop_main.exe` inside the extracted folder (first launch seeds `%LOCALAPPDATA%\JARVIS_AI\.env` from `.env.example`).

---

## Distribution Asset & Checksum
- **Asset:** `JARVIS_AI-Windows-x64.zip` (CI artifact `id: 15230194198`, size `222,567,350` bytes on Run `46056443504`)
- **Reference SHA-256 Reported Prior to Stabilization:** `2fc35dd7ceaf0b5d16a01cb329e19e2124769e4ce36dcdc29bb20c96745e8b88`
- **Local SHA-256 Verification Status:** **PENDING** (could not be verified locally because `gh` CLI is not installed and unauthenticated GitHub Actions artifact download returned `401 Unauthorized`; future workflow builds on `build-windows-exe.yml` emit `JARVIS_AI-Windows-x64.zip.sha256` directly in the artifact).

---

## Known Limitations & Testing Warnings
- **Unverified End-to-End Compiled ZIP Extraction Run:** While the CI `--packaging-smoke-test` passed on `windows-2022` outside the repository root, full interactive launch of the downloaded `JARVIS_AI-Windows-x64.zip` in `C:\JARVIS_RELEASE_TEST` has not yet been executed locally due to the missing local ZIP download.
- **Unverified Live Microphone/Speaker Acoustic Capture in Packaging Context:** Faster-Whisper loading, Piper WAV synthesis (`44,588` bytes), and openWakeWord model loading were verified from Python source; live room microphone transcription & speaker playback through the compiled `.exe` remain untested pending extracted `.exe` execution.
- **OpenWakeWord Model Licensing Notice:** The `openwakeword` library is licensed under Apache-2.0, while pre-trained `hey_jarvis` models carry `CC-BY-NC-SA-4.0` (non-commercial) licensing terms unless custom-trained/replaced.
