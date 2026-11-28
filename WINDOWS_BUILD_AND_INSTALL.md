# JARVIS AI — Windows Executable Build & Installation Guide

This guide explains how to download, verify, extract, configure, launch, troubleshoot, and uninstall the Windows x64 standalone distribution of **JARVIS AI Desktop** (`PySide6 / Qt 6 + Nuitka + MSVC`).

> **Important:** `JARVIS_AI-Windows-x64.zip` is **not self-contained for AI/speech weights**. It bundles the JARVIS executable, Python 3.13 runtime, PySide6/Qt 6 libraries, and required DLLs, while **Ollama, `qwen3.5:4b`, Faster-Whisper weights, Piper voice weights, and openWakeWord ONNX weights remain separate external prerequisites** installed on your PC.

---

## 1. Supported Windows Environment

- **Operating System:** Windows 10 or Windows 11 (64-bit / x64).
- **Verified Test Environment:** Intel Core i7 (11th Gen), 16 GB RAM, 512 GB SSD running CPU inference locally (other hardware configurations have not yet been formally benchmarked).
- **Prerequisites (if missing):** [Microsoft Visual C++ Redistributable (x64)](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist) and [Ollama for Windows](https://ollama.com).

---

## 2. Downloading the Windows ZIP

1. Open `https://github.com/Aqib-55/JARVIS_AI` on GitHub and open the **Actions** tab (or **Releases** once a release is published).
2. Open the latest passing **Build JARVIS AI Windows x64 Desktop** run (for example run `46056443504`).
3. Download the **`JARVIS_AI-Windows-x64`** artifact (contains `JARVIS_AI-Windows-x64.zip`).
4. Verify archive integrity before extracting:
   ```powershell
   Get-FileHash .\JARVIS_AI-Windows-x64.zip -Algorithm SHA256
   ```
   Compare the hash with the `.sha256` file in the artifact (or release checksum).

---

## 3. Extracting the Distribution

1. Right-click `JARVIS_AI-Windows-x64.zip` -> **Extract All…** into a clean folder outside system-protected directories, such as `C:\Apps\JARVIS_AI\`.
2. **Do not** run the executable from inside Windows Explorer's ZIP preview window; it requires the surrounding DLLs and Qt platform plugins inside the extracted folder.
3. Bundled files include:
   - Compiled JARVIS executable (`desktop_main.exe` inside the standalone distribution folder)
   - Qt 6 (`PySide6`) libraries and Windows plugins
   - Python runtime and native DLLs (`onnxruntime`, PortAudio, etc.)
   - `.env.example` template and `README_FIRST_RUN.txt`

---

## 4. Install Ollama & Pull Qwen Model (External Prerequisites)

1. Download and install [Ollama for Windows](https://ollama.com).
2. Ensure Ollama is running on loopback `http://127.0.0.1:11434`.
3. Pull the configured local model:
   ```powershell
   ollama pull qwen3.5:4b
   ```

---

## 5. Install Local Voice Models (Optional for Voice I/O)

Text chat and all 26 tools work without speech models. To enable local voice input, speech output, and `"Hey JARVIS"` wake-word detection, populate `%LOCALAPPDATA%\JARVIS_AI\models\` with:

- `models\stt\faster-whisper-base\` (`config.json`, `model.bin`, `tokenizer.json`, `preprocessor_config.json`, `vocabulary.txt`)
- `models\tts\` (`en_GB-alan-medium.onnx` and `en_GB-alan-medium.onnx.json`)
- `models\wakeword\` (`hey_jarvis_v0.1.onnx`, `melspectrogram.onnx`, `embedding_model.onnx`)

If you also have the source repository checked out, run `setup_local_models.py` targeting the packaged user directory:

```powershell
$env:JARVIS_HOME = "$env:LOCALAPPDATA\JARVIS_AI"
.\.venv\Scripts\python.exe setup_local_models.py
```

---

## 6. First-Run Configuration & Persistent User Data Paths

On first launch, JARVIS leaves the extracted program directory read-only and stores all writable runtime files in:

```text
%LOCALAPPDATA%\JARVIS_AI\
├── .env                  # Auto-seeded once from .env.example (never overwritten)
├── data\jarvis.db        # SQLite memory, preferences, and task/conversation history
├── logs\jarvis_desktop.log
├── workspace\            # Sandboxed folder for file-management tools
├── recordings\           # Temporary voice captures
└── models\               # STT / TTS / Wake-word ONNX models
```

Optional override: set environment variable `JARVIS_HOME` to a custom folder before launching.

---

## 7. Starting & Smoke-Testing the Application

Double-click the extracted executable (`desktop_main.exe`) inside the extracted folder to open the desktop window.

To verify Qt runtime initialization, bundled module imports, and writable `%LOCALAPPDATA%\JARVIS_AI` paths without Ollama or microphone hardware:

```powershell
.\desktop_main.exe --packaging-smoke-test
```

---

## 8. Troubleshooting

- **Missing VCRUNTIME / DLL errors:** Ensure you extracted the complete ZIP folder rather than copying only `.exe`, and install Microsoft VC++ Redistributable x64.
- **Ollama Unavailable / Connection Refused:** Confirm Ollama is running (`ollama list` shows `qwen3.5:4b`) and `.env` uses `OLLAMA_BASE_URL=http://127.0.0.1:11434`.
- **Voice Recognition / Piper / Wake-Word Unavailable:** Verify model files exist under `%LOCALAPPDATA%\JARVIS_AI\models\` or inspect `%LOCALAPPDATA%\JARVIS_AI\logs\jarvis_desktop.log`.
- **Microphone Capture Failure:** Select your active input device on the **Settings** page and grant Windows Microphone privacy permission for desktop apps.

---

## 9. Uninstallation

1. Close JARVIS cleanly so background workers and audio streams stop.
2. Delete the extracted program folder (`C:\Apps\JARVIS_AI\`).
3. If you also want to erase your saved memory database, `.env`, logs, workspace files, and local voice models, delete `%LOCALAPPDATA%\JARVIS_AI\`.

---

## 10. Rebuilding Locally (Windows x64 with Visual Studio 2022 MSVC)

```powershell
python -m pip install -r requirements.txt "PySide6==6.12.0" "Nuitka==4.1.1"
python scripts/prepare_desktop_build.py
pyside6-deploy -c pysidedeploy.spec --force --mode standalone --verbose
```
