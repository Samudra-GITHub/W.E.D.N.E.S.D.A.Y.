"""Offline speech with Piper, the default voice engine away from Windows.

Piper is an optional install (``pip install -e .[linux]``) and is GPL-licensed, so it runs as a
separate process and is never imported. Voices are files the user downloads; nothing is fetched here.
"""

import base64
import importlib.util
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from typing import Dict, List, Optional

from backend.friday.config import get_settings
from backend.friday.voice.base import BaseTTSProvider
from schemas.contracts import TTSSynthesisResponse

MAX_CHARS = 2000
TIMEOUT_SECONDS = 60


class PiperSpeechProvider(BaseTTSProvider):
    def __init__(self, settings=None) -> None:
        self._settings = settings or get_settings()

    def name(self) -> str:
        return "piper"

    def _voices(self) -> Dict[str, Path]:
        """Installed voices by name. A voice needs both its model and its settings file."""
        folder = Path(self._settings.piper_voices_path)
        return {p.stem: p for p in sorted(folder.glob("*.onnx")) if p.with_name(p.name + ".json").is_file()}

    def is_available(self) -> bool:
        return importlib.util.find_spec("piper") is not None and bool(self._voices())

    def get_available_voices(self) -> List[str]:
        return list(self._voices())

    def synthesize(self, text: str, voice_name: Optional[str] = None) -> TTSSynthesisResponse:
        # One line per sentence group: Piper treats each input line as a separate utterance.
        spoken = " ".join((text or "").split())[:MAX_CHARS]
        if not spoken:
            return TTSSynthesisResponse(status="error", details="Input text is empty")
        voices = self._voices()
        wanted = voice_name or self._settings.tts_voice_name
        if wanted and wanted not in voices:
            return TTSSynthesisResponse(status="error", details=f"The voice '{wanted}' is not installed")
        if not voices:
            return TTSSynthesisResponse(status="model_not_installed", details="No Piper voice is installed")
        model = voices[wanted] if wanted else next(iter(voices.values()))

        with tempfile.TemporaryDirectory(prefix="wednesday-tts-") as folder:
            out = Path(folder) / "speech.wav"
            try:
                run = subprocess.run(
                    [sys.executable, "-m", "piper", "-m", str(model), "-f", str(out)],
                    input=spoken, capture_output=True, text=True, encoding="utf-8", timeout=TIMEOUT_SECONDS,
                )
            except subprocess.TimeoutExpired:
                return TTSSynthesisResponse(status="error", details="Speech synthesis timed out")
            if run.returncode != 0 or not out.is_file():
                reason = (run.stderr.strip().splitlines() or ["unknown error"])[-1]
                return TTSSynthesisResponse(status="error", details=f"Speech synthesis failed: {reason}")
            with wave.open(str(out), "rb") as wav:
                duration = round(wav.getnframes() / wav.getframerate(), 2)
            audio = out.read_bytes()
        return TTSSynthesisResponse(
            status="ok",
            audio_base64=base64.b64encode(audio).decode("ascii"),
            audio_format="wav",
            duration_seconds=duration,
            details=f"Offline synthesis with Piper ({model.stem})",
        )
