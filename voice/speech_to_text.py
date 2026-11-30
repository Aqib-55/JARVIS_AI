"""
Speech-to-Text (STT) module for JARVIS AI — Local Mode.

Converts microphone audio into text using:
  - Faster-Whisper (default, local CPU INT8 inference)
  - MockSTTEngine (testing)

Cloud STT services (such as Google SpeechRecognition) are removed/prohibited.
"""

import ctypes
import importlib.util
import json
import logging
import os
import threading
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from config.settings import settings

logger = logging.getLogger(__name__)

_DLL_DIR_HANDLES: list[Any] = []
_PRELOADED_DLL_PATHS: set[str] = set()
_LAST_WHISPER_IMPORT_ERROR: str = ""


def _prepare_windows_dll_paths() -> list[str]:
    """
    Ensure native DLL directories and shared libraries required by CTranslate2 /
    Faster-Whisper are resolvable in both development and Nuitka frozen builds.
    """
    added_dirs: list[str] = []
    if os.name != "nt":
        return added_dirs

    candidate_dirs: list[Path] = []
    seen_dirs: set[str] = set()

    def _add_candidate(path: Path | None) -> None:
        if path is None:
            return
        try:
            resolved = str(path.resolve())
        except OSError:
            resolved = str(path)
        norm = resolved.lower()
        if norm not in seen_dirs and path.is_dir():
            seen_dirs.add(norm)
            candidate_dirs.append(path)

    # Check packaged bundle root, ctranslate2 subdir, and active package spec location
    resource_root = Path(settings.RESOURCE_ROOT)
    _add_candidate(resource_root / "ctranslate2")
    _add_candidate(resource_root)

    try:
        ct_spec = importlib.util.find_spec("ctranslate2")
        if ct_spec and ct_spec.submodule_search_locations:
            for loc in ct_spec.submodule_search_locations:
                _add_candidate(Path(loc))
    except Exception:
        pass

    add_dll_directory = getattr(os, "add_dll_directory", None)
    for cand in candidate_dirs:
        if add_dll_directory is not None:
            try:
                handle = add_dll_directory(str(cand))
                _DLL_DIR_HANDLES.append(handle)
                added_dirs.append(str(cand))
            except OSError:
                pass

    # If Nuitka standalone placed ctranslate2 DLLs outside ctranslate2/ (or inside it
    # while running as a frozen executable), preload them in dependency order so
    # LoadLibraryExW resolves ctranslate2._ext cleanly regardless of working directory.
    if settings.IS_PACKAGED or (resource_root / "ctranslate2.dll").is_file():
        for dll_name in ("libiomp5md.dll", "cudnn64_9.dll", "ctranslate2.dll"):
            for cand in candidate_dirs:
                dll_file = cand / dll_name
                if dll_file.is_file():
                    key = str(dll_file).lower()
                    if key not in _PRELOADED_DLL_PATHS:
                        try:
                            ctypes.CDLL(str(dll_file))
                            _PRELOADED_DLL_PATHS.add(key)
                        except OSError as exc:
                            logger.warning("Failed to preload %s: %s", dll_file, exc)
                    break

    return added_dirs


def diagnose_faster_whisper_import() -> tuple[bool, str]:
    """
    Verify Faster-Whisper and native CTranslate2 extension imports without
    masking underlying dependency or DLL load errors as 'not installed'.
    """
    global _LAST_WHISPER_IMPORT_ERROR
    _prepare_windows_dll_paths()

    try:
        import ctranslate2  # noqa: F401
        import faster_whisper  # noqa: F401
        from faster_whisper import WhisperModel  # noqa: F401

        # ctranslate2.__init__ ignores "No module named 'ctranslate2._ext'" silently;
        # explicitly confirm the native C++ extension and core classes exist.
        import ctranslate2._ext  # noqa: F401

        _ = WhisperModel
        if not hasattr(ctranslate2, "Translator"):
            raise ImportError("ctranslate2 native Translator symbol is unavailable.")
    except ImportError as exc:
        missing_name = getattr(exc, "name", "") or ""
        if isinstance(exc, ModuleNotFoundError) and missing_name == "faster_whisper":
            msg = (
                f"faster-whisper is not installed ({type(exc).__name__}: {exc}). "
                "Install it with: pip install faster-whisper"
            )
        else:
            msg = f"Faster-Whisper runtime import failed ({type(exc).__name__}: {exc})"
        _LAST_WHISPER_IMPORT_ERROR = msg
        return False, msg
    except Exception as exc:
        msg = f"Faster-Whisper initialization error ({type(exc).__name__}: {exc})"
        _LAST_WHISPER_IMPORT_ERROR = msg
        return False, msg

    _LAST_WHISPER_IMPORT_ERROR = ""
    return True, ""

# Core files required by faster-whisper / ctranslate2 for fully offline loading.
# Note: preprocessor_config.json is optional for Systran/faster-whisper-base in
# faster-whisper 1.2.1 (FeatureExtractor falls back to 80-bin 16kHz defaults),
# while tokenizer.json is required so tokenizers.Tokenizer never hits HF Hub.
_REQUIRED_WHISPER_FILES = (
    "config.json",
    "model.bin",
    "tokenizer.json",
)
_VOCAB_WHISPER_FILES = ("vocabulary.txt", "vocabulary.json")


def verify_whisper_model_files(model_dir: Path) -> tuple[bool, list[str]]:
    """
    Verify that a local Faster-Whisper model directory exists and contains
    all required model files for offline loading.

    Returns:
        (is_valid, missing_descriptions)
    """
    if not model_dir.exists() or not model_dir.is_dir():
        return False, [f"directory not found: {model_dir}"]

    missing: list[str] = []
    for filename in _REQUIRED_WHISPER_FILES:
        file_path = model_dir / filename
        if not file_path.is_file() or file_path.stat().st_size == 0:
            missing.append(filename)

    if not any(
        (model_dir / v).is_file() and (model_dir / v).stat().st_size > 0
        for v in _VOCAB_WHISPER_FILES
    ):
        missing.append("vocabulary.txt (or vocabulary.json)")

    preproc = model_dir / "preprocessor_config.json"
    if preproc.is_file():
        try:
            json.loads(preproc.read_text(encoding="utf-8"))
        except Exception:
            missing.append("preprocessor_config.json (corrupted JSON)")

    return len(missing) == 0, missing


class BaseSTTEngine(ABC):
    """Abstract base class for all Speech-to-Text engines."""

    @abstractmethod
    def listen_and_transcribe(
        self,
        timeout: float = 5.0,
        phrase_time_limit: float = 12.0,
        cancel_event: threading.Event | None = None,
    ) -> str:
        """
        Record audio from the microphone and transcribe it into text.

        Returns:
            Transcribed text string, or empty string if no speech or cancelled.
        """
        ...

    @abstractmethod
    def is_available(self) -> bool:
        """Verify whether microphone and recognition dependencies are operational."""
        ...


class FasterWhisperEngine(BaseSTTEngine):
    """
    Offline neural speech recognition using faster-whisper.
    Runs locally on CPU with int8 quantization for high privacy and zero cloud dependencies.

    Model is loaded once from a verified local directory and reused for all
    subsequent transcriptions. Never downloads models at runtime or startup.
    """

    def __init__(
        self,
        model_size: str | None = None,
        language: str | None = None,
        device: str | None = None,
        compute_type: str | None = None,
        model_path: str | Path | None = None,
    ) -> None:
        self.model_size = model_size or settings.WHISPER_MODEL_SIZE
        if model_path is not None:
            self.model_path = Path(model_path)
        elif model_size is not None:
            candidate = Path(model_size)
            if candidate.is_dir() or os.sep in model_size or "/" in model_size:
                self.model_path = candidate
            else:
                self.model_path = settings.WHISPER_MODEL_DIR / f"faster-whisper-{model_size}"
        else:
            self.model_path = settings.WHISPER_MODEL_PATH

        raw_lang = language or settings.WHISPER_LANGUAGE
        self.language: str | None = None if raw_lang.lower() == "auto" else raw_lang
        self.device = device or settings.WHISPER_DEVICE
        self.compute_type = compute_type or settings.WHISPER_COMPUTE_TYPE
        self._model = None
        self._lock = threading.Lock()
        self.last_error: str = ""

    @staticmethod
    def _package_installed() -> bool:
        ok, _ = diagnose_faster_whisper_import()
        return ok

    @staticmethod
    def get_package_error() -> str:
        _, err = diagnose_faster_whisper_import()
        return err

    def get_status_detail(self) -> tuple[bool, str]:
        """Return (is_ready, diagnostic_detail) distinguishing package vs model issues."""
        ok_pkg, pkg_err = diagnose_faster_whisper_import()
        if not ok_pkg:
            self.last_error = pkg_err
            return False, pkg_err
        ok_files, missing = verify_whisper_model_files(self.model_path)
        if not ok_files:
            msg = (
                f"Local Faster-Whisper model not found or incomplete at '{self.model_path}'. "
                f"Missing: {', '.join(missing)}. "
                "Run 'python setup_local_models.py' once to download Systran/faster-whisper-base."
            )
            self.last_error = msg
            return False, msg
        self.last_error = ""
        return True, "Ready"

    def is_available(self) -> bool:
        """Check that faster-whisper is importable AND local model files are present."""
        ok, _ = self.get_status_detail()
        return ok

    def _validate_model_files(self) -> Path:
        """Ensure required local model files exist; never download at runtime."""
        ok, missing = verify_whisper_model_files(self.model_path)
        if not ok:
            msg = (
                f"Local Faster-Whisper model not found or incomplete at '{self.model_path}'. "
                f"Missing: {', '.join(missing)}. "
                "Run 'python setup_local_models.py' once to download Systran/faster-whisper-base."
            )
            self.last_error = msg
            raise RuntimeError(msg)
        return self.model_path

    def _get_model(self):
        """Load the verified local Whisper model once and cache it. Thread-safe."""
        if self._model is None:
            with self._lock:
                if self._model is None:
                    ok_pkg, pkg_err = diagnose_faster_whisper_import()
                    if not ok_pkg:
                        self.last_error = pkg_err
                        raise RuntimeError(pkg_err)
                    model_dir = self._validate_model_files()
                    from faster_whisper import WhisperModel
                    logger.info(
                        "Loading local Faster-Whisper model from '%s' on %s (%s)...",
                        model_dir, self.device, self.compute_type,
                    )
                    self._model = WhisperModel(
                        str(model_dir),
                        device=self.device,
                        compute_type=self.compute_type,
                        local_files_only=True,
                    )
                    self.last_error = ""
                    logger.info("Local Faster-Whisper model loaded.")
        return self._model

    @staticmethod
    def _audio_to_float32_16k(audio_source: Any):
        """
        Convert audio input (np.ndarray, BytesIO, file path) to a 16 kHz mono float32
        NumPy array so faster-whisper never depends on PyAV's metadata_errors flag.
        """
        import numpy as np

        if isinstance(audio_source, np.ndarray):
            arr = audio_source.astype(np.float32, copy=False)
            if arr.ndim > 1:
                arr = arr.mean(axis=1)
            return arr

        import soundfile as sf

        if hasattr(audio_source, "seek"):
            audio_source.seek(0)
        data, sr = sf.read(audio_source, dtype="float32")
        if data.ndim > 1:
            data = data.mean(axis=1)
        if sr != 16000 and len(data) > 0:
            target_len = max(1, int(round(len(data) * 16000 / sr)))
            data = np.interp(
                np.linspace(0, len(data) - 1, target_len),
                np.arange(len(data)),
                data,
            ).astype(np.float32)
        return data

    def transcribe_audio(
        self,
        audio_source: Any,
        language: str | None = None,
    ) -> tuple[str, str]:
        """
        Transcribe a NumPy array, WAV BytesIO buffer, or audio file path locally.

        Returns:
            (transcribed_text, detected_language)
        """
        target_lang = self.language if language is None else language
        audio_array = self._audio_to_float32_16k(audio_source)
        model = self._get_model()
        segments, info = model.transcribe(
            audio_array,
            language=target_lang,
            beam_size=2,
            vad_filter=True,
        )
        transcription = " ".join(s.text.strip() for s in segments).strip()
        lang_detected = getattr(info, "language", "unknown")
        logger.info(
            "Whisper transcription [lang=%s]: '%s'", lang_detected, transcription
        )
        return transcription, lang_detected

    def listen_and_transcribe(
        self,
        timeout: float = 5.0,
        phrase_time_limit: float = 12.0,
        cancel_event: threading.Event | None = None,
    ) -> str:
        """
        Capture a single spoken utterance via local sounddevice + Silero VAD
        and transcribe it locally with Faster-Whisper (used for standalone /voice PTT).
        """
        ok_pkg, pkg_err = diagnose_faster_whisper_import()
        if not ok_pkg:
            self.last_error = pkg_err
            raise RuntimeError(pkg_err)
        self._validate_model_files()

        from voice.wake_word import MicrophoneCapture, SileroSpeechEndpointDetector

        mic = MicrophoneCapture()
        if not mic.start():
            logger.error("Microphone unavailable: %s", mic.last_error)
            return ""

        vad = SileroSpeechEndpointDetector(max_utterance_seconds=phrase_time_limit)
        try:
            audio_f32 = vad.capture_utterance(
                read_chunk_fn=mic.read_frame,
                await_speech_timeout=timeout,
                cancel_event=cancel_event,
            )
        finally:
            mic.stop()

        if audio_f32 is None or len(audio_f32) == 0:
            logger.info("No speech detected before timeout.")
            return ""

        try:
            transcription, _ = self.transcribe_audio(audio_f32)
            return transcription
        except RuntimeError as e:
            logger.error("Faster-Whisper error: %s", e)
            raise
        except Exception as e:
            logger.error("Unexpected STT error: %s", e)
            return ""


class MockSTTEngine(BaseSTTEngine):
    """
    Mock STT engine for automated testing without audio hardware.
    Populates recognized text from an in-memory queue.
    """

    def __init__(self, queue: list[str] | None = None) -> None:
        self.queue: list[str] = queue or []
        self.call_count = 0

    def is_available(self) -> bool:
        return True

    def enqueue(self, text: str) -> None:
        self.queue.append(text)

    def listen_and_transcribe(
        self,
        timeout: float = 5.0,
        phrase_time_limit: float = 12.0,
        cancel_event: threading.Event | None = None,
    ) -> str:
        self.call_count += 1
        if cancel_event and cancel_event.is_set():
            return ""
        if self.queue:
            return self.queue.pop(0)
        return ""


def get_stt_engine(name: str | None = None, **kwargs: Any) -> BaseSTTEngine:
    """
    Factory function to retrieve or instantiate a local STT engine.

    Only 'faster_whisper' and 'mock' are permitted. Cloud/legacy engines are blocked.
    """
    engine_name = (name or settings.STT_ENGINE).lower().strip()

    if engine_name == "mock":
        return MockSTTEngine(**kwargs)

    if engine_name in ("faster_whisper", "faster-whisper"):
        engine = FasterWhisperEngine(**kwargs)
        ok_pkg, pkg_err = diagnose_faster_whisper_import()
        if not ok_pkg:
            engine.last_error = pkg_err
            raise RuntimeError(pkg_err)
        ok, missing = verify_whisper_model_files(engine.model_path)
        if not ok:
            msg = (
                f"Local Faster-Whisper model not ready at '{engine.model_path}' "
                f"(missing: {', '.join(missing)}). "
                "Run 'python setup_local_models.py' to download it. "
                "Automatic runtime download is disabled."
            )
            engine.last_error = msg
            logger.warning(msg)
        return engine

    if engine_name in ("speech_recognition", "google"):
        raise RuntimeError(
            "Cloud/legacy SpeechRecognition STT is removed and prohibited when LOCAL_AI_ONLY=true. "
            "Use 'faster_whisper' for local speech recognition."
        )

    if settings.LOCAL_AI_ONLY:
        raise RuntimeError(
            f"Unknown STT engine '{engine_name}' requested in LOCAL_AI_ONLY mode. "
            "Set VOICE_STT_PROVIDER=faster_whisper in .env."
        )
    raise ValueError(f"Unsupported STT engine '{engine_name}'. Use 'faster_whisper'.")
