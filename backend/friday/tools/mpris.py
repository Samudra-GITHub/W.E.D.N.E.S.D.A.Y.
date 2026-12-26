"""Media control on Linux through MPRIS, the interface desktop media players share.

Uses systemd's ``busctl`` with fixed arguments and no shell. Unlike Windows media keys, MPRIS
reports the player's state, so the result can be checked instead of assumed.
"""

import json
import shutil
import subprocess
import time
from typing import Any, Callable, Dict, List, Optional

PREFIX = "org.mpris.MediaPlayer2."
OBJECT = "/org/mpris/MediaPlayer2"
PLAYER = "org.mpris.MediaPlayer2.Player"
METHODS = {"play": "Play", "pause": "Pause", "play_pause": "PlayPause", "next": "Next", "previous": "Previous"}
SETTLE_SECONDS = 1.5


def busctl(*args: str) -> Any:
    """Run one busctl command on the user's bus and return its JSON output, if any."""
    if not shutil.which("busctl"):
        raise RuntimeError("Media control on Linux needs systemd's busctl, which was not found.")
    run = subprocess.run(["busctl", "--user", "--json=short", *args], capture_output=True, text=True, timeout=5)
    if run.returncode != 0:
        raise RuntimeError(f"The media player did not respond: {run.stderr.strip()[:200]}")
    return json.loads(run.stdout) if run.stdout.strip() else None


class MprisController:
    def __init__(self, bus: Callable[..., Any] = busctl, sleep: Callable[[float], None] = time.sleep) -> None:
        self.bus, self.sleep = bus, sleep

    def _get(self, player: str, prop: str) -> Any:
        return (self.bus("get-property", player, OBJECT, PLAYER, prop) or {}).get("data")

    def _pick(self) -> Optional[str]:
        """The player that is playing, or else a paused one, or else any."""
        names: List[str] = sorted(r["name"] for r in self.bus("list") or [] if r.get("name", "").startswith(PREFIX))
        order = {"Playing": 0, "Paused": 1}
        ranked = []
        for name in names:
            try:
                ranked.append((order.get(self._get(name, "PlaybackStatus"), 2), name))
            except RuntimeError:
                continue  # it closed, or isn't answering
        return min(ranked)[1] if ranked else None

    def _confirmed(self, action: str, before: Dict[str, Any], after: Dict[str, Any]) -> bool:
        if action == "play":
            return after["status"] == "Playing"
        if action == "pause":
            return after["status"] in ("Paused", "Stopped")
        if action == "play_pause":
            return after["status"] != before["status"]
        return after["track"] != before["track"]

    def _state(self, player: str) -> Dict[str, Any]:
        return {"status": self._get(player, "PlaybackStatus"), "track": self._get(player, "Metadata")}

    def control(self, action: str) -> Dict[str, Any]:
        player = self._pick()
        if player is None:
            raise RuntimeError("No media player is running.")
        before = self._state(player)
        self.bus("call", player, OBJECT, PLAYER, METHODS[action])
        after = before
        for _ in range(int(SETTLE_SECONDS / 0.1)):
            after = self._state(player)
            if self._confirmed(action, before, after):
                break
            self.sleep(0.1)
        return {
            "action": action,
            "dispatched": True,
            "transport": "mpris",
            "player": player[len(PREFIX):].split(".instance")[0],
            "playback_status": after["status"],
            "confirmed": self._confirmed(action, before, after),
        }
