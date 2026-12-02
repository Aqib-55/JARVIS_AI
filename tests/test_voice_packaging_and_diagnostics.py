"""Tests for Windows voice runtime packaging configuration and unmasked diagnostics."""

from __future__ import annotations

import builtins
import configparser
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

from config.settings import _PROJECT_ROOT, settings
from core.agent import JarvisAgent
from desktop.services.backend_adapter import BackendAdapter
from providers.base import BaseProvider, ModelResponse
from tools.registry import ToolRegistry
from voice.speech_to_text import (
    FasterWhisperEngine,
    _prepare_windows_dll_paths,
    diagnose_faster_whisper_import,
    get_stt_engine,
    verify_whisper_model_files,
)
from voice.text_to_speech import (
    PiperEngine,
    diagnose_piper_import,
    get_tts_engine,
    verify_piper_model_files,
)
from voice.wake_word import verify_wakeword_model_files
from voice.voice_controller import UnavailableSTTEngine, VoiceController


class _DummyProvider(BaseProvider):
    def connect(self) -> bool:
        return True

    def generate(self, messages, system_instruction=None) -> ModelResponse:
        return ModelResponse(text="ok")

    def generate_with_tools(self, messages, tool_declarations, system_instruction=None) -> ModelResponse:
        return ModelResponse(text="ok")

    def send_function_results(self, messages, function_calls, function_responses, tool_declarations, system_instruction=None) -> ModelResponse:
        return ModelResponse(text="ok")

    def get_provider_name(self) -> str:
        return "mock"

    def get_model_name(self) -> str:
        return "mock"


def test_pysidedeploy_and_nuitka_voice_config():
    spec_path = _PROJECT_ROOT / "pysidedeploy.spec"
    assert spec_path.is_file()

    parser = configparser.ConfigParser()
    parser.read(spec_path, encoding="utf-8")
    extra_args = parser.get("nuitka", "extra_args")

    required_flags = [
        "--user-package-configuration-file=scripts/nuitka_voice.config.yml",
        "--disable-cache=bytecode",
        "--include-package=faster_whisper",
        "--include-package=ctranslate2",
        "--include-package=tokenizers",
        "--include-package=huggingface_hub",
        "--include-package=httpx2",
        "--include-package=httpcore2",
        "--include-package=filelock",
        "--include-package=piper",
        "--include-package-data=faster_whisper:assets/*",
        "--include-package-data=piper:espeak-ng-data/*",
        "--nofollow-import-to=torch",
        "--nofollow-import-to=ctranslate2.converters",
        "--nofollow-import-to=piper.train",
    ]
    for flag in required_flags:
        assert flag in extra_args, f"Missing required Nuitka flag in pysidedeploy.spec: {flag}"

    # Nuitka 4.1.1 hits ModuleRegistry assert micro_passes == 0 if --include-package=av
    # forces scanning both .py and .pyd pairs; av is automatically followed cleanly instead.
    assert "--include-package=av" not in extra_args
    # piper.voice imports piper.tashkeel unconditionally at module load time
    assert "--nofollow-import-to=piper.tashkeel" not in extra_args

    yaml_path = _PROJECT_ROOT / "scripts" / "nuitka_voice.config.yml"
    assert yaml_path.is_file()
    cfg = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    by_mod = {entry["module-name"]: entry for entry in cfg}
    assert "ctranslate2" in by_mod
    dll_entry = by_mod["ctranslate2"]["dlls"][0]
    assert dll_entry["dest_path"] == "ctranslate2"
    assert set(["ctranslate2", "libiomp5md", "cudnn64_9"]).issubset(
        set(dll_entry["from_filenames"]["prefixes"])
    )
    assert "av._core" in by_mod
    av_deps = set(by_mod["av._core"]["implicit-imports"][0]["depends"])
    assert {"av._cyutil", "av.utils"}.issubset(av_deps)
    assert "scipy._external.array_api_compat.numpy" in by_mod
    aac_deps = set(
        by_mod["scipy._external.array_api_compat.numpy"]["implicit-imports"][0]["depends"]
    )
    assert {
        "scipy._external.array_api_compat.numpy.fft",
        "scipy._external.array_api_compat.common._fft",
    }.issubset(aac_deps)


def test_faster_whisper_import_does_not_mask_dll_load_errors(monkeypatch):
    real_import = builtins.__import__
    monkeypatch.delitem(sys.modules, "ctranslate2._ext", raising=False)

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "ctranslate2._ext" or (name == "ctranslate2" and fromlist and "_ext" in fromlist):
            raise ImportError("DLL load failed while importing _ext: The specified module could not be found.")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    ok, detail = diagnose_faster_whisper_import()
    assert ok is False
    assert "DLL load failed" in detail
    assert "pip install faster-whisper" not in detail

    with pytest.raises(RuntimeError, match="DLL load failed"):
        get_stt_engine("faster_whisper")


def test_faster_whisper_missing_package_reports_install_hint(monkeypatch):
    real_import = builtins.__import__
    monkeypatch.delitem(sys.modules, "faster_whisper", raising=False)

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "faster_whisper":
            exc = ModuleNotFoundError("No module named 'faster_whisper'")
            exc.name = "faster_whisper"
            raise exc
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    ok, detail = diagnose_faster_whisper_import()
    assert ok is False
    assert "faster-whisper is not installed" in detail
    assert FasterWhisperEngine._package_installed() is False


def test_piper_import_does_not_mask_submodule_errors(monkeypatch):
    real_import = builtins.__import__
    monkeypatch.delitem(sys.modules, "piper.phonemize_espeak", raising=False)
    monkeypatch.delitem(sys.modules, "piper.tashkeel", raising=False)

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name in ("piper.phonemize_espeak", "piper.tashkeel"):
            exc = ModuleNotFoundError(f"No module named '{name}'")
            exc.name = name
            raise exc
        if name == "" and fromlist and ("phonemize_espeak" in fromlist or "tashkeel" in fromlist):
            exc = ModuleNotFoundError("No module named 'piper.tashkeel'")
            exc.name = "piper.tashkeel"
            raise exc
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    ok, detail = diagnose_piper_import()
    assert ok is False
    assert "Piper TTS runtime import failed" in detail
    assert "pip install piper-tts" not in detail


def test_voice_controller_keeps_tts_alive_when_stt_fails(db):
    agent = JarvisAgent(provider=_DummyProvider(), registry=ToolRegistry(), db=db)
    agent.initialize()
    mock_tts = PiperEngine(model_path=settings.PIPER_MODEL_PATH, voice=settings.PIPER_VOICE)

    with patch("voice.voice_controller.get_stt_engine", side_effect=RuntimeError("DLL load failed while importing _ext")), \
         patch("voice.voice_controller.get_tts_engine", return_value=mock_tts):
        vc = VoiceController(agent=agent)

    assert isinstance(vc._stt, UnavailableSTTEngine)
    diag = vc.get_diagnostics()
    assert diag["stt_available"] is False
    assert "DLL load failed" in diag["stt_error"]
    assert diag["tts_engine"] == "PiperEngine"


def test_backend_adapter_preserves_voice_init_error_in_health_and_ptt(db, monkeypatch):
    from PySide6.QtWidgets import QApplication

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    _ = QApplication.instance() or QApplication([])
    agent = JarvisAgent(provider=_DummyProvider(), registry=ToolRegistry(), db=db)
    agent.initialize()

    with patch("desktop.services.backend_adapter.VoiceController", side_effect=RuntimeError("ctranslate2._ext failed to load")):
        adapter = BackendAdapter(agent=agent, registry=ToolRegistry(), db=db)

    snap = adapter.get_health_snapshot()
    assert "ctranslate2._ext failed to load" in snap.last_error

    unavailable_reasons: list[str] = []
    adapter.speech_unavailable.connect(unavailable_reasons.append)
    started = adapter.trigger_push_to_talk()
    assert started is False
    assert any("ctranslate2._ext failed to load" in msg for msg in unavailable_reasons)


def test_prepare_windows_dll_paths_handles_missing_and_valid_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "RESOURCE_ROOT", tmp_path)
    (tmp_path / "ctranslate2").mkdir()
    dirs = _prepare_windows_dll_paths()
    if os.name == "nt":
        assert any("ctranslate2" in d for d in dirs)


@pytest.mark.skipif(
    not (
        verify_whisper_model_files(_PROJECT_ROOT / "models" / "stt" / "faster-whisper-base")[0]
        and verify_piper_model_files(_PROJECT_ROOT / "models" / "tts", "en_GB-alan-medium")[0]
        and verify_wakeword_model_files(_PROJECT_ROOT / "models" / "wakeword", "hey jarvis")[0]
    ),
    reason="Local STT/TTS/wake-word model weights not present in workspace",
)
def test_smoke_test_with_installed_models_loads_voice_stack(tmp_path):
    # Verify running against active workspace where local STT/TTS/wake models exist
    env = dict(os.environ)
    env["JARVIS_HOME"] = str(_PROJECT_ROOT)
    env["QT_QPA_PLATFORM"] = "offscreen"

    smoke = subprocess.run(
        [sys.executable, str(_PROJECT_ROOT / "desktop_main.py"), "--packaging-smoke-test"],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert smoke.returncode == 0, f"STDOUT: {smoke.stdout}\nSTDERR: {smoke.stderr}"
    assert "SMOKE_CHECK runtime_imports=PASS" in smoke.stdout
    assert "stt=PASS(model_loaded)" in smoke.stdout
    assert "tts=PASS(voice_loaded_and_synthesized)" in smoke.stdout
    assert "wake=PASS(model_loaded)" in smoke.stdout
    assert "PASS: Packaging smoke test succeeded" in smoke.stdout
