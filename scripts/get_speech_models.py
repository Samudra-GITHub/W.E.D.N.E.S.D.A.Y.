"""Download the optional offline speech models: Whisper to listen, and a Piper voice to speak.

About 210 MB from Hugging Face, into ~/.friday/models. The app itself never downloads models.
Run after `pip install -e ".[linux]"`:

    .venv/bin/python scripts/get_speech_models.py
"""

import shutil
import tempfile
from pathlib import Path

from huggingface_hub import hf_hub_download, snapshot_download

MODELS = Path.home() / ".friday" / "models"
VOICE = "en_US-ljspeech-medium"  # trained on a public-domain recording


def main() -> None:
    print("Whisper base.en (MIT)...")
    snapshot_download(
        "Systran/faster-whisper-base.en",
        revision="3d3d5dee26484f91867d81cb899cfcf72b96be6c",
        local_dir=str(MODELS / "faster-whisper-base.en"),
    )
    print(f"Piper voice {VOICE} (public domain)...")
    (MODELS / "piper").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        for suffix in (".onnx.json", ".onnx"):
            got = hf_hub_download(
                "rhasspy/piper-voices",
                f"en/en_US/ljspeech/medium/{VOICE}{suffix}",
                revision="6992629d6fdfcf57cbf19cae34e747a532a390f6",
                local_dir=folder,
            )
            shutil.move(got, MODELS / "piper" / f"{VOICE}{suffix}")
    print(f"Done. Models are in {MODELS}")


if __name__ == "__main__":
    main()
