"""What replaces the Windows-only parts elsewhere: Piper speech, MPRIS media, and an honest location answer."""

import base64
import subprocess
import wave
from types import SimpleNamespace

import pytest

from backend.friday.location.unsupported_provider import UnsupportedLocationProvider
from backend.friday.tools import media_tool, mpris
from backend.friday.tools.media_tool import ControlMediaTool
from backend.friday.tools.mpris import METHODS, PREFIX, MprisController
from backend.friday.voice import piper_speech
from backend.friday.voice.piper_speech import PiperSpeechProvider
from backend.friday.voice.service import VoiceService
from schemas.contracts import FixStatus


# ---- Piper ----------------------------------------------------------------------

@pytest.fixture
def piper(tmp_path, monkeypatch):
    for name in ("amy", "bob"):
        (tmp_path / f"{name}.onnx").touch()
        (tmp_path / f"{name}.onnx.json").touch()
    (tmp_path / "half-downloaded.onnx").touch()
    calls = []

    def run(command, input, **kwargs):
        calls.append((command, input))
        with wave.open(command[command.index("-f") + 1], "wb") as wav:
            wav.setnchannels(1), wav.setsampwidth(2), wav.setframerate(22050)
            wav.writeframes(b"\0\0" * 11025)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(piper_speech.subprocess, "run", run)
    monkeypatch.setattr(piper_speech.importlib.util, "find_spec", lambda name: object())
    provider = PiperSpeechProvider(SimpleNamespace(piper_voices_path=tmp_path, tts_voice_name=None))
    provider.calls = calls
    return provider


def test_piper_speaks_with_a_complete_voice_and_passes_text_only_as_input(piper):
    assert piper.is_available() and piper.get_available_voices() == ["amy", "bob"]
    result = piper.synthesize("Hello;\n$(rm -rf ~)", "bob")
    assert result.status == "ok" and result.duration_seconds == 0.5
    assert base64.b64decode(result.audio_base64)[:4] == b"RIFF"
    command, spoken = piper.calls[0]
    assert command[command.index("-m", 2 + 1) + 1].endswith("bob.onnx")
    assert spoken == "Hello; $(rm -rf ~)" and not any("rm" in part for part in command[1:3])


@pytest.mark.parametrize("voice", ["nobody", "../../etc/passwd", "half-downloaded"])
def test_piper_refuses_a_voice_that_is_not_installed(piper, voice):
    result = piper.synthesize("Hello", voice)
    assert result.status == "error" and "not installed" in result.details and piper.calls == []


def test_piper_reports_failures(piper, monkeypatch):
    assert piper.synthesize("  ").status == "error"
    monkeypatch.setattr(piper_speech.subprocess, "run", lambda c, **k: subprocess.CompletedProcess(c, 1, "", "trace\nbad model"))
    assert "bad model" in piper.synthesize("Hello").details


@pytest.mark.parametrize("wanted, engine", [("piper", "piper"), ("windows_sapi", "windows_sapi"), ("typo", "windows_sapi")])
def test_the_speech_engine_setting_is_used(tmp_path, wanted, engine):
    settings = SimpleNamespace(tts_provider=wanted, piper_voices_path=tmp_path, tts_voice_name=None)
    assert VoiceService(settings=settings).tts_provider.name() == engine


# ---- Media ----------------------------------------------------------------------

class Bus:
    """Two players; ``obeys`` is whether they react to commands."""

    def __init__(self, obeys=True, **players):
        self.players = {PREFIX + n: {"PlaybackStatus": s, "Metadata": 1} for n, s in players.items()}
        self.obeys, self.sent = obeys, []

    def __call__(self, verb, *args):
        if verb == "list":
            return [{"name": n} for n in self.players] + [{"name": "org.freedesktop.Notifications"}]
        player = self.players[args[0]]
        if verb == "get-property":
            return {"type": "s", "data": player[args[3]]}
        self.sent.append((args[0][len(PREFIX):], args[3]))
        if self.obeys:
            playing = player["PlaybackStatus"] == "Playing"
            if args[3] in ("Next", "Previous"):
                player["Metadata"] += 1
            else:
                player["PlaybackStatus"] = {"Play": "Playing", "Pause": "Paused"}.get(args[3], "Paused" if playing else "Playing")


@pytest.mark.parametrize("action", METHODS)
def test_media_goes_to_the_playing_player_and_is_confirmed(action):
    bus = Bus(aaa="Paused", spotify="Playing")
    result = MprisController(bus, sleep=lambda s: None).control(action)
    assert bus.sent == [("spotify", METHODS[action])] and result["confirmed"] and result["player"] == "spotify"


def test_media_never_claims_what_the_player_did_not_do():
    result = MprisController(Bus(obeys=False, spotify="Playing"), sleep=lambda s: None).control("pause")
    assert result["confirmed"] is False and result["playback_status"] == "Playing"
    with pytest.raises(RuntimeError, match="No media player"):
        MprisController(Bus(), sleep=lambda s: None).control("pause")


@pytest.mark.asyncio
async def test_the_media_tool_verifies_only_a_confirmed_change(monkeypatch):
    monkeypatch.setattr(media_tool.sys, "platform", "linux")
    for obeys in (True, False):
        bus = Bus(obeys=obeys, spotify="Playing")
        monkeypatch.setattr(media_tool, "MprisController", lambda: MprisController(bus, sleep=lambda s: None))
        output = await ControlMediaTool().execute({"action": "pause"})
        verified, details = await ControlMediaTool().verify({"action": "pause"}, output)
        assert verified is obeys and "spotify" in details


def test_a_missing_busctl_is_explained(monkeypatch):
    monkeypatch.setattr(mpris.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError, match="busctl"):
        mpris.busctl("list")


# ---- Location -------------------------------------------------------------------

@pytest.mark.asyncio
async def test_unsupported_location_says_so_without_inventing_a_position():
    fix = await UnsupportedLocationProvider().get_current_location()
    assert fix.status == FixStatus.UNAVAILABLE and fix.latitude is None
    assert "only supported on Windows" in fix.details
