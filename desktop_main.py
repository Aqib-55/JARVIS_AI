r"""
JARVIS AI — Native Windows Desktop Application Entry Point (PySide6 / Qt 6).

Run:
    .\.venv\Scripts\python.exe desktop_main.py

Verify packaged bundle without Ollama/audio hardware:
    .\.venv\Scripts\python.exe desktop_main.py --packaging-smoke-test

Existing CLI entry point remains preserved:
    .\.venv\Scripts\python.exe main.py
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def run_packaging_smoke_test() -> int:
    """
    Verify compiled Qt GUI, backend imports, and writable persistent app-data paths
    under QT_QPA_PLATFORM=offscreen without starting Ollama, models, or microphone.
    """
    os.environ["QT_QPA_PLATFORM"] = "offscreen"

    try:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication, QWidget

        app = QApplication.instance() or QApplication(["jarvis_smoke"])
        probe_widget = QWidget()
        _ = probe_widget.sizeHint()

        # Import desktop UI, icons & adapter
        from config.settings import settings
        from desktop.main_window import JarvisMainWindow
        from desktop.resources.icons.icon_factory import create_jarvis_icon
        from desktop.services.backend_adapter import BackendAdapter

        # Import existing agent, provider, memory, and voice subsystems
        from core.agent import JarvisAgent
        from memory.database import DatabaseManager
        from memory.memory_manager import MemoryManager
        from providers.factory import get_provider
        from providers.ollama import OllamaProvider
        from voice.conversation_manager import HandsFreeConversationManager
        from voice.speech_to_text import (
            FasterWhisperEngine,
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
        from voice.voice_controller import VoiceController
        from voice.wake_word import (
            OpenWakeWordDetector,
            verify_wakeword_model_files,
        )

        # Verify third-party runtime imports and native extensions explicitly
        ok_fw, fw_err = diagnose_faster_whisper_import()
        if not ok_fw:
            raise RuntimeError(f"Faster-Whisper/CTranslate2 check failed: {fw_err}")

        import av
        import ctranslate2
        import faster_whisper
        from faster_whisper import WhisperModel
        from faster_whisper.utils import get_assets_path
        import huggingface_hub
        from huggingface_hub import snapshot_download
        import numpy as np
        import onnxruntime
        import openwakeword
        from openwakeword.model import Model as OpenWakeWordModel
        import sounddevice
        import soundfile
        import tokenizers
        from tokenizers import Tokenizer

        ok_piper, piper_err = diagnose_piper_import()
        if not ok_piper:
            raise RuntimeError(f"Piper TTS runtime check failed: {piper_err}")

        import piper
        from piper import PiperVoice
        from piper.phonemize_espeak import ESPEAK_DATA_DIR
        from piper.tashkeel import TashkeelDiacritizer

        # Confirm bundled non-Python voice assets exist inside the runtime distribution
        whisper_assets_dir = Path(get_assets_path())
        if not (whisper_assets_dir / "silero_vad_v6.onnx").is_file():
            raise RuntimeError(f"Bundled Silero VAD asset missing in {whisper_assets_dir}")
        if not Path(ESPEAK_DATA_DIR).is_dir():
            raise RuntimeError(f"Bundled eSpeak-ng data directory missing: {ESPEAK_DATA_DIR}")

        # Construct engines via factories (must pass without requiring user model weights)
        stt_engine = get_stt_engine("faster_whisper")
        tts_engine = get_tts_engine("piper")
        wake_detector = OpenWakeWordDetector()
        if not wake_detector.package_installed():
            raise RuntimeError("openwakeword / onnxruntime package check failed.")

        # Exercise offline initialization cleanly when user model files exist on disk
        stt_model_ok, stt_missing = verify_whisper_model_files(settings.WHISPER_MODEL_PATH)
        if stt_model_ok:
            if isinstance(stt_engine, FasterWhisperEngine):
                stt_engine._get_model()
            stt_status = "PASS(model_loaded)"
        else:
            stt_status = f"MISSING_MODELS({','.join(stt_missing)})"

        tts_model_ok, _, tts_missing = verify_piper_model_files(
            settings.PIPER_MODEL_PATH, settings.PIPER_VOICE
        )
        if tts_model_ok:
            import tempfile

            if isinstance(tts_engine, PiperEngine):
                tts_engine._get_voice()
                with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                    wav_probe = Path(tf.name)
                try:
                    tts_engine.synthesize_to_wav("Packaging check complete.", wav_probe)
                finally:
                    wav_probe.unlink(missing_ok=True)
            tts_status = "PASS(voice_loaded_and_synthesized)"
        else:
            tts_status = f"MISSING_MODELS({','.join(tts_missing)})"

        wake_ok, _, wake_missing = verify_wakeword_model_files(
            settings.WAKE_WORD_MODEL_DIR, settings.WAKE_WORD_PHRASE
        )
        if wake_ok:
            wake_detector.load()
            wake_status = "PASS(model_loaded)"
        else:
            wake_status = f"MISSING_MODELS({','.join(wake_missing)})"

        # Confirm key symbols are bound cleanly (never optimized away)
        _ = (
            Qt,
            JarvisMainWindow,
            BackendAdapter,
            JarvisAgent,
            DatabaseManager,
            MemoryManager,
            get_provider,
            OllamaProvider,
            HandsFreeConversationManager,
            FasterWhisperEngine,
            PiperEngine,
            VoiceController,
            av,
            ctranslate2,
            faster_whisper,
            WhisperModel,
            huggingface_hub,
            snapshot_download,
            np,
            onnxruntime,
            openwakeword,
            OpenWakeWordModel,
            sounddevice,
            soundfile,
            tokenizers,
            Tokenizer,
            piper,
            PiperVoice,
            TashkeelDiacritizer,
        )

        icon = create_jarvis_icon()
        if icon.isNull():
            raise RuntimeError("create_jarvis_icon() returned null QIcon")

        # Verify persistent app data root and write capability without disturbing user data
        for required_dir in (
            settings.APP_DATA_DIR,
            settings.DATA_DIR,
            settings.LOG_DIR,
            settings.WORKSPACE_DIR,
            settings.WHISPER_MODEL_DIR,
            settings.PIPER_MODEL_PATH,
            settings.WAKE_WORD_MODEL_DIR,
        ):
            required_dir.mkdir(parents=True, exist_ok=True)

        probe_file = settings.DATA_DIR / ".packaging_smoke_probe"
        probe_file.write_text("ok", encoding="utf-8")
        if probe_file.read_text(encoding="utf-8") != "ok":
            raise RuntimeError(f"Writable data verification failed at {probe_file}")
        probe_file.unlink(missing_ok=True)

        probe_widget.deleteLater()
        app.processEvents()

        print(f"SMOKE_CHECK runtime_imports=PASS stt={stt_status} tts={tts_status} wake={wake_status}")
        print(
            "PASS: Packaging smoke test succeeded | "
            f"packaged={settings.IS_PACKAGED} | "
            f"app_data_dir={settings.APP_DATA_DIR} | "
            f"resource_root={settings.RESOURCE_ROOT}"
        )
        return 0
    except Exception as exc:
        print(f"FAIL: Packaging smoke test failed: {exc}", file=sys.stderr)
        return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="JARVIS AI Desktop Application")
    parser.add_argument(
        "--packaging-smoke-test",
        action="store_true",
        help="Verify Qt runtime, packaged imports, and persistent data directory cleanly.",
    )
    args, remaining = parser.parse_known_args(argv)

    if args.packaging_smoke_test:
        return run_packaging_smoke_test()

    from desktop.app import run_desktop_app

    return run_desktop_app([sys.argv[0], *remaining])


if __name__ == "__main__":
    sys.exit(main())
