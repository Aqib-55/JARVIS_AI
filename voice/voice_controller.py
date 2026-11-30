"""
Voice Controller for JARVIS AI.

Coordinates the complete voice pipeline:
Microphone Input -> STT -> Voice Commands / JarvisAgent -> Response Synthesis -> TTS
Manages AudioState transitions, Push-to-Talk and Continuous modes,
and clean fallback to text mode upon hardware errors.
"""

import logging
import threading
from enum import Enum
from typing import Any, Callable

from core.agent import JarvisAgent
from voice.speech_to_text import BaseSTTEngine, get_stt_engine
from voice.text_to_speech import BaseTTSEngine, get_tts_engine

logger = logging.getLogger(__name__)


class AudioState(str, Enum):
    """Current audio subsystem operational state."""
    IDLE = "idle"
    LISTENING = "listening"
    PROCESSING = "processing"
    SPEAKING = "speaking"
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    ERROR = "error"


class VoiceMode(str, Enum):
    """Operational mode for JARVIS interaction."""
    TEXT = "text"
    PUSH_TO_TALK = "push_to_talk"
    CONTINUOUS = "continuous"


class UnavailableSTTEngine(BaseSTTEngine):
    """Fallback placeholder recording an STT initialization error without crashing TTS."""

    def __init__(self, reason: str) -> None:
        self.last_error = reason

    def listen_and_transcribe(
        self,
        timeout: float = 5.0,
        phrase_time_limit: float = 12.0,
        cancel_event: threading.Event | None = None,
    ) -> str:
        raise RuntimeError(self.last_error)

    def is_available(self) -> bool:
        return False


class UnavailableTTSEngine(BaseTTSEngine):
    """Fallback placeholder recording a TTS initialization error without crashing STT."""

    def __init__(self, reason: str) -> None:
        self.last_error = reason

    def speak(
        self,
        text: str,
        interrupt_event: threading.Event | None = None,
        on_playback_start: Callable[[], None] | None = None,
    ) -> bool:
        return False

    def stop(self) -> None:
        pass

    def set_rate(self, rate: int) -> None:
        pass

    def set_volume(self, volume: float) -> None:
        pass

    def is_available(self) -> bool:
        return False


class VoiceController:
    """
    Orchestrates speech input, voice commands, agent execution,
    and voice output without duplicating core agent logic.
    """

    def __init__(
        self,
        agent: JarvisAgent,
        stt_engine: BaseSTTEngine | None = None,
        tts_engine: BaseTTSEngine | None = None,
        mode: VoiceMode = VoiceMode.PUSH_TO_TALK,
        on_state_change: Callable[[AudioState], None] | None = None,
        on_transcription: Callable[[str], None] | None = None,
        on_speech_unavailable: Callable[[str], None] | None = None,
    ) -> None:
        self._agent = agent
        self._stt_error: str = ""
        self._tts_error: str = ""

        if stt_engine is not None:
            self._stt = stt_engine
        else:
            try:
                self._stt = get_stt_engine()
            except Exception as exc:
                self._stt_error = str(exc)
                logger.error("STT subsystem initialization failed: %s", exc)
                self._stt = UnavailableSTTEngine(self._stt_error)

        if tts_engine is not None:
            self._tts = tts_engine
        else:
            try:
                self._tts = get_tts_engine()
            except Exception as exc:
                self._tts_error = str(exc)
                logger.error("TTS subsystem initialization failed: %s", exc)
                self._tts = UnavailableTTSEngine(self._tts_error)

        if stt_engine is None and tts_engine is None and self._stt_error and self._tts_error:
            raise RuntimeError(
                f"Voice subsystems unavailable — STT: {self._stt_error} | TTS: {self._tts_error}"
            )
        self._mode = mode
        self._state = AudioState.IDLE

        self._on_state_change = on_state_change
        self._on_transcription = on_transcription
        self._on_speech_unavailable = on_speech_unavailable

        self._stop_listening_event = threading.Event()
        self._interrupt_speech_event = threading.Event()
        self._last_response: str = ""
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    #  State & Mode Management
    # ------------------------------------------------------------------

    @property
    def state(self) -> AudioState:
        return self._state

    @property
    def mode(self) -> VoiceMode:
        return self._mode

    def set_mode(self, mode: VoiceMode) -> None:
        """Switch conversation mode."""
        self._mode = mode
        logger.info("VoiceController mode changed to: %s", mode.value)

    def _set_state(self, state: AudioState) -> None:
        """Internal helper to update state and trigger notification callback on change."""
        if self._state == state:
            return
        self._state = state
        logger.debug("VoiceController state: %s", state.value)
        if self._on_state_change:
            try:
                self._on_state_change(state)
            except Exception as e:
                logger.error("State change callback error: %s", e)

    # ------------------------------------------------------------------
    #  Voice Command Interception
    # ------------------------------------------------------------------

    def _handle_voice_command(self, text: str) -> tuple[bool, str]:
        """
        Check if the recognized text is a meta voice control command.
        Returns: (is_handled, response_message)
        """
        clean = text.lower().strip().strip(".?!")

        # Strip wake-prefix if present
        if clean.startswith("jarvis "):
            clean = clean[7:].strip()
        elif clean.startswith("jarvis,"):
            clean = clean[7:].strip()

        if clean in ("stop speaking", "be quiet", "shut up", "silence"):
            self.stop_speaking()
            return True, "Stopped speaking."

        if clean in ("stop listening", "go to sleep", "stand down"):
            self._stop_listening_event.set()
            self._set_state(AudioState.IDLE)
            return True, "Continuous listening stopped."

        if clean in ("start listening", "wake up"):
            self.set_mode(VoiceMode.CONTINUOUS)
            return True, "Continuous voice mode activated."

        if clean in ("switch to text mode", "text mode"):
            self.set_mode(VoiceMode.TEXT)
            return True, "Switched to text mode."

        if clean in ("switch to voice mode", "voice mode"):
            self.set_mode(VoiceMode.PUSH_TO_TALK)
            return True, "Switched to voice mode."

        if clean in ("repeat that", "what did you say", "repeat"):
            if self._last_response:
                return True, self._last_response
            return True, "I haven't said anything yet."

        if clean in ("what can you do", "help", "list capabilities"):
            overview = (
                "I can manage files and folders, monitor system CPU and RAM, "
                "manage notes and reminders, evaluate calculations, write Python code, "
                "and execute approved computer tasks."
            )
            return True, overview

        return False, ""

    # ------------------------------------------------------------------
    #  Execution Cycle (Push-to-Talk)
    # ------------------------------------------------------------------

    def listen_and_process(self, timeout: float = 6.0) -> str:
        """
        Execute a single push-to-talk voice turn:
        Listen -> Transcribe -> Process via Agent -> Speak response.
        """
        if self._mode == VoiceMode.TEXT:
            return ""

        self._interrupt_speech_event.clear()
        self._set_state(AudioState.LISTENING)

        # 1. Speech Recognition
        try:
            transcription = self._stt.listen_and_transcribe(
                timeout=timeout,
                cancel_event=self._stop_listening_event,
            )
        except RuntimeError as e:
            logger.error("STT setup/runtime error: %s", e)
            self._set_state(AudioState.ERROR)
            return str(e)
        except Exception as e:
            logger.error("Microphone listening error: %s", e)
            self._set_state(AudioState.ERROR)
            return f"Microphone error: {e}"

        if not transcription:
            self._set_state(AudioState.IDLE)
            return ""

        logger.info("Recognized voice input: '%s'", transcription)
        if self._on_transcription:
            self._on_transcription(transcription)

        # 2. Check Meta Voice Commands
        is_cmd, cmd_resp = self._handle_voice_command(transcription)
        if is_cmd:
            self.speak_response(cmd_resp)
            return cmd_resp

        # 3. Process via Agent
        self._set_state(AudioState.PROCESSING)
        try:
            agent_response = self._agent.process_message(transcription)
            self._last_response = agent_response
        except Exception as e:
            logger.error("Agent execution error from voice: %s", e)
            self._set_state(AudioState.ERROR)
            agent_response = f"An error occurred while executing your request: {e}"

        # 4. Spoken Output (speak_response handles SPEAKING/IDLE transitions)
        self.speak_response(agent_response)
        return agent_response

    # ------------------------------------------------------------------
    #  Continuous Conversation Mode
    # ------------------------------------------------------------------

    def run_continuous_listening(
        self,
        max_silence_cycles: int = 5,
        on_turn_complete: Callable[[str, str], None] | None = None,
    ) -> None:
        """
        Continuously listen for consecutive user questions until interrupted
        or explicit stop command is given.
        """
        self.set_mode(VoiceMode.CONTINUOUS)
        self._stop_listening_event.clear()
        consecutive_silence = 0

        logger.info("Starting continuous voice interaction loop.")

        while not self._stop_listening_event.is_set():
            if self._agent.is_emergency_stopped:
                logger.warning("Emergency stop triggered. Halting continuous voice mode.")
                self.speak_response("Emergency stop active. Voice mode halted.")
                break

            response = self.listen_and_process(timeout=5.0)

            if response:
                consecutive_silence = 0
                if on_turn_complete:
                    on_turn_complete("voice_input", response)
            else:
                consecutive_silence += 1
                if consecutive_silence >= max_silence_cycles:
                    logger.info("Exiting continuous listening due to prolonged silence.")
                    break

        self._set_state(AudioState.IDLE)

    # ------------------------------------------------------------------
    #  Voice Playback & Interruption
    # ------------------------------------------------------------------

    def speak_response(self, text: str) -> bool:
        """
        Convert text response to speech safely.
        Transitions to AudioState.SPEAKING only after audio generation succeeds
        and playback begins. If speech generation/playback fails, notifies the
        caller without claiming spoken playback succeeded.
        """
        if not text:
            self._set_state(AudioState.IDLE)
            return True

        def _on_playback_start() -> None:
            self._set_state(AudioState.SPEAKING)

        import inspect
        speak_params = inspect.signature(self._tts.speak).parameters
        if "on_playback_start" in speak_params:
            success = self._tts.speak(
                text,
                interrupt_event=self._interrupt_speech_event,
                on_playback_start=_on_playback_start,
            )
        else:
            success = self._tts.speak(text, interrupt_event=self._interrupt_speech_event)
            if success:
                _on_playback_start()

        if not success and not self._interrupt_speech_event.is_set():
            reason = getattr(self._tts, "last_error", "") or (
                "Piper voice model missing or audio output unavailable"
            )
            logger.warning("Speech output unavailable: %s", reason)
            if self._on_speech_unavailable:
                try:
                    self._on_speech_unavailable(reason)
                except Exception as e:
                    logger.error("Speech unavailable callback error: %s", e)

        self._set_state(AudioState.IDLE)
        return success

    def stop_speaking(self) -> None:
        """Interrupt active TTS playback immediately."""
        self._interrupt_speech_event.set()
        self._tts.stop()
        self._set_state(AudioState.IDLE)
        logger.info("Voice output halted by user request.")

    def cancel_listening(self) -> None:
        """Cancel active microphone recording."""
        self._stop_listening_event.set()
        self._set_state(AudioState.IDLE)
        logger.info("Voice listening cancelled.")

    # ------------------------------------------------------------------
    #  Diagnostics
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_engine_error(engine: Any, is_ok: bool, init_err: str) -> str:
        if is_ok:
            return ""
        if init_err:
            return init_err
        detail_fn = getattr(engine, "get_status_detail", None)
        if callable(detail_fn):
            try:
                ok, detail = detail_fn()
                if not ok and isinstance(detail, str) and detail:
                    return detail
            except Exception:
                pass
        raw_err = getattr(engine, "last_error", "")
        return raw_err if isinstance(raw_err, str) else ""

    def get_diagnostics(self) -> dict[str, Any]:
        """Check availability and status of audio subsystems."""
        stt_ok = bool(self._stt.is_available())
        tts_ok = bool(self._tts.is_available())
        return {
            "mode": self._mode.value,
            "state": self._state.value,
            "stt_available": stt_ok,
            "tts_available": tts_ok,
            "stt_engine": type(self._stt).__name__,
            "tts_engine": type(self._tts).__name__,
            "stt_error": self._extract_engine_error(self._stt, stt_ok, self._stt_error),
            "tts_error": self._extract_engine_error(self._tts, tts_ok, self._tts_error),
        }
