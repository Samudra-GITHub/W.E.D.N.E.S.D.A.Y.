"""Invented fire facts are flagged; honest ways of writing real ones are not."""

import pytest

from backend.friday.conversation.orchestrator import ConversationOrchestrator
from backend.friday.earth.fire_check import unmatched_fire_claims
from backend.friday.models.base import BaseModelAdapter, ModelResponse
from backend.friday.policy.broker import CapabilityBroker
from backend.friday.tools.registry import ToolRegistry
from backend.friday.tools.world_tools import GetActiveFiresTool
from schemas.contracts import ConversationRequest, FireRecord, FiresResponse, PermissionType, ProviderStatus, SessionPolicy

DARWIN = {"latitude": -12.5, "longitude": 130.8}
FIRES = {"ok": True, "total_detections": 1239, "fires": [
    {"latitude": -17.14122, "longitude": 133.06334, "frp_mw": 197.41},
    {"latitude": -13.5, "longitude": 131.25, "frp_mw": 40.0},
]}
NOTHING = {"ok": True, "total_detections": 0, "fires": []}
FAILED = {"ok": False, "details": "NASA FIRMS rate limit reached"}


def check(answer, out=FIRES, question="Any fires near Darwin?", extra=()):
    return unmatched_fire_claims(answer, question, [("get_active_fires", DARWIN, out), *extra])


@pytest.mark.parametrize("answer, claims", [
    ("The strongest is **512.3 MW**.", ["512.3 MW"]),
    ("There were 4,500 fire detections.", ["4,500 fire detections"]),
    ("One burned at (-23.70, 133.88).", ["-23.70, 133.88"]),
    ("- Latitude: -23.70, Longitude: 133.88", ["-23.70, Longitude: 133.88"]),
    ("It sits at 23.70°S, 133.88°E.", ["23.70°S, 133.88°E"]),
    ("Two stand out: 197 MW and 350 megawatts, then 350 megawatts.", ["350 megawatts"]),
])
def test_invented_facts_are_flagged(answer, claims):
    assert check(answer) == claims


@pytest.mark.parametrize("answer", [
    "The strongest is 197.41 MW, then 40 MW.",
    "The strongest is 197.4 MW, or roughly 200 MW, and I found about 1,200 detections.",
    "1,239 detections, 2 of the strongest fires listed. 1239 active fire detections in all.",
    "They are at (-17.14, 133.06) and 13.5°S, 131.25°E, near -12.5, 130.8.",
    "**Latitude:** -17.1412, **Longitude:** 133.0633",
    "Only 3 detections were over 100 MW, and none above 500 MW. Most were between 5 and 40 MW.",
    "In the past 24 hours, fires were detected. The 2026 wildfires were worse.",
    "The power readings were 5.5, 40.2 and so on.",
    "No fires were found.",
])
def test_honest_wording_is_left_alone(answer):
    assert check(answer) == []


@pytest.mark.parametrize("out", [NOTHING, FAILED])
def test_a_failed_or_empty_lookup_supports_no_fires(out):
    assert check("I found 12 detections, the strongest 80 MW.", out) == ["12 detections", "80 MW"]
    assert check("There were 0 detections near Darwin.", out) == []


def test_facts_from_the_question_or_another_tool_are_not_inventions():
    assert check("Nothing reached 750 MW.", question="Any fires of 750 MW?") == []
    events = ("get_natural_events", {}, {"events": [{"title": "Fire", "latitude": 34.1, "longitude": -118.2}]})
    assert check("EONET lists 3000 wildfires, one at (34.1, -118.2).", extra=[events]) == []
    assert unmatched_fire_claims("There are 900 fires at 80 MW.", "", [events]) == [], "no fire lookup, nothing to check"


class Fires:
    async def get_fires(self, limit, near):
        return FiresResponse(status=ProviderStatus.OK, provider="NASA FIRMS", attribution="NASA", retrieved_at="2026-10-29T05:00:00Z",
                             count=1, total_detections=1, fires=[FireRecord(latitude=-13.5, longitude=131.25, frp_mw=40)])


class Broken:
    async def get_fires(self, limit, near):
        raise RuntimeError("boom")


@pytest.mark.asyncio
@pytest.mark.parametrize("provider, permissions, flagged", [
    (Fires(), {PermissionType.WORLD_READ}, ["910 MW"]),
    (Broken(), {PermissionType.WORLD_READ}, ["40 MW", "910 MW"]),
    (Fires(), set(), ["40 MW", "910 MW"]),
], ids=["worked", "crashed", "not allowed"])
async def test_a_turn_reports_invented_fires(provider, permissions, flagged):
    replies = [
        ModelResponse(content="", tool_calls=[{"function": {"name": "get_active_fires", "arguments": DARWIN}}]),
        ModelResponse(content="One fire at 40 MW, and another at 910 MW."),
    ]

    class Scripted(BaseModelAdapter):
        async def is_available(self):
            return True

        async def chat(self, messages, tools=None):
            return replies.pop(0)

    registry = ToolRegistry()
    registry.register(GetActiveFiresTool(provider))
    broker = CapabilityBroker(registry=registry, session_policy=SessionPolicy(allowed_permissions=permissions, allowed_workspace_root="."))
    turn = await ConversationOrchestrator(model_adapter=Scripted(), registry=registry, broker=broker).execute_turn(
        ConversationRequest(message="Any fires near Darwin?"))
    assert turn.unmatched_mentions == flagged
