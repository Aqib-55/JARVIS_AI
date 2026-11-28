# JARVIS AI — Testing Guide & Verification Suite

Automated testing is mandatory for ensuring agent reliability, safety enforcement, persistent storage correctness, desktop UI responsiveness, and regression protection.

---

## 1. Running the Test Suite

Run all automated tests using the project virtual environment:

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

Targeted suites:
```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_desktop_ui.py tests/test_runtime_paths.py tests/test_release_stabilization.py -v
```

---

## 2. Test Suite Overview

The pytest suite covers core agent, tools, security, persistence, local AI, voice, runtime paths, and the PySide6 desktop GUI:

| Test Module | Domain Covered |
|---|---|
| `tests/test_agent_lifecycle.py` | Multi-turn autonomous loops, tool execution, emergency stop halting, confirmation rejection |
| `tests/test_calculator.py` | Safe AST arithmetic, operators, syntax validation, division by zero |
| `tests/test_database.py` | SQLite v2 schema initialization, task/session history tracking |
| `tests/test_desktop_ui.py` | Window geometry, 5-page navigation, 26 tools catalog, SQLite Memory UI, offline/online cards, non-blocking worker responsiveness, modal confirmation wired to `TaskExecutor`, voice visualizer & shutdown |
| `tests/test_enhanced_permissions.py` | L0–L3 permission gates, emergency stop, workspace allowlist boundaries |
| `tests/test_enhanced_planner.py` | Multi-step dependency validation, progression, cancellation, retries |
| `tests/test_extended_tools.py` | File management (rename, copy, move, delete), system automation, productivity, dev tools |
| `tests/test_faster_whisper_local.py` | Verified local STT directory check (`models/stt/faster-whisper-base/`), offline load enforcement |
| `tests/test_filesystem.py` | Workspace sandboxing, path traversal protection, CRUD tools |
| `tests/test_hands_free_voice.py` | OpenWakeWord ONNX checks, conversation state machine, privacy controls |
| `tests/test_memory_manager.py` | Facts, preferences, tool metrics, cross-domain search |
| `tests/test_offline_and_voice_fixes.py` | Piper `.onnx` + `.onnx.json` discovery, prompt/diagnostics grounding |
| `tests/test_ollama_provider.py` | Ollama loopback config, streaming deltas, native tool schemas, response normalization |
| `tests/test_permissions.py` | Baseline permission tier checks |
| `tests/test_registry.py` | Tool registration, schema export, parameter validation |
| `tests/test_release_stabilization.py` | Cross-restart SQLite persistence & deletion, 4-tier permissions/emergency stop, unreachable Ollama handling, `.env.example` & CI workflow validation |
| `tests/test_runtime_paths.py` | Dev-mode paths, `JARVIS_HOME` override, packaged `%LOCALAPPDATA%\JARVIS_AI` resolution, `.env` preservation, icon pre-build, outside-repo `--packaging-smoke-test` |
| `tests/test_settings.py` | Ollama loopback validation, threshold/limit validation |
| `tests/test_voice.py` | Text-to-speech sanitization, Push-to-Talk controller, voice commands |

---

## 3. GitHub Actions Automation

- **Pull Request & `main` CI (`.github/workflows/ci.yml`):** Job **`CI Tests`** installs dependencies, checks syntax/secrets, generates & verifies the app icon, and executes `pytest -v` on `windows-2022` without rebuilding the Nuitka bundle.
- **Windows Executable Packaging (`.github/workflows/build-windows-exe.yml`):** Compiles the standalone Windows x64 executable via `pyside6-deploy` (Nuitka 4.1.1 + Visual Studio 2022 MSVC x64), executes `--packaging-smoke-test` outside the repository root, computes SHA-256, and uploads `JARVIS_AI-Windows-x64`.

---

## 4. Test Isolation Policy

All unit and UI automated tests use temporary SQLite databases (`tmp_path`), mocked/stubbed providers, and temporary `JARVIS_HOME` overrides so tests never depend on personal `.env` files, personal SQLite data, cloud accounts, or external API keys. Live model/audio checks (`test_qwen_code.py`, live microphone capture) are run explicitly against local Ollama and downloaded `models/`.
