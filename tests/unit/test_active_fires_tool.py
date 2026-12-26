"""The assistant's active-fires tool: searching, honest failure, key privacy, sources, and the globe."""

import httpx
import pytest

from backend.friday.conversation.orchestrator import ConversationOrchestrator
from backend.friday.earth.actions import actions_for_tool_result
from backend.friday.tools.world_tools import GetActiveFiresTool
from backend.friday.world.cache import WorldDataCache
from backend.friday.world.fires import FireProvider

HEADER = "latitude,longitude,bright_ti4,acq_date,acq_time,satellite,confidence,frp,daynight\n"
# A weak detection near Athens, a stronger one 100 km or so away, and a far stronger one in Australia.
ROWS = (
    "38.0,23.8,330,2026-10-29,0412,N20,n,5.5,D\n"
    "38.9,23.7,340,2026-10-29,0412,N20,h,40,D\n"
    "-12.6,130.2,360,2026-10-29,0412,N20,h,900,D\n"
)
ATHENS = {"latitude": 38.0, "longitude": 23.7}


def tool(handler, key="SECRETKEY"):
    return GetActiveFiresTool(FireProvider(cache=WorldDataCache(), transport=httpx.MockTransport(handler), map_key=key))


def serving(body, status=200):
    return tool(lambda r: httpx.Response(status, text=body))


@pytest.mark.asyncio
async def test_a_place_search_keeps_weak_fires_nearby_and_counts_all_of_them():
    out = await serving(HEADER + ROWS).execute({**ATHENS, "limit": 1})
    assert out["ok"] and out["total_detections"] == 2 and out["returned"] == 1
    assert out["fires"][0]["frp_mw"] == 40 and out["fires"][0]["distance_km"] == pytest.approx(100, abs=2)

    out = await serving(HEADER + ROWS).execute({**ATHENS, "radius_km": 20})
    assert [f["frp_mw"] for f in out["fires"]] == [5.5]


@pytest.mark.asyncio
async def test_worldwide_is_strongest_first_and_one_download_serves_later_questions():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, text=HEADER + ROWS)

    t = tool(handler)
    out = await t.execute({})
    assert out["area"] == "worldwide" and [f["frp_mw"] for f in out["fires"]] == [900, 40, 5.5]
    assert "distance_km" not in out["fires"][0]
    await t.execute(ATHENS)
    assert "distance_km" not in (await t.execute({}))["fires"][0], "a place search leaves the cached records alone"
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_nothing_found_is_a_real_answer_but_failures_are_not():
    t = serving(HEADER + ROWS)
    out = await t.execute({"latitude": 0.0, "longitude": -150.0})
    assert out["ok"] and out["status"] == "empty" and out["total_detections"] == 0
    assert (await t.verify({}, out))[0] is True

    for failing, reason in [
        (serving("", 503), "503"),
        (serving("Invalid MAP_KEY.", 400), "FIRMS_MAP_KEY"),
        (tool(lambda r: pytest.fail("no request without a key"), key=""), "FIRMS_MAP_KEY"),
    ]:
        out = await failing.execute({})
        ok, message = await failing.verify({}, out)
        assert not out["ok"] and not ok and reason in message


@pytest.mark.asyncio
@pytest.mark.parametrize("arguments", [{"latitude": 38.0}, {"longitude": 23.7}, {"radius_km": 100}])
async def test_half_a_place_is_refused_rather_than_answered_for_the_world(arguments):
    out = await serving(HEADER + ROWS).execute(arguments)
    assert not out["ok"] and "latitude and longitude" in out["details"]


@pytest.mark.asyncio
async def test_the_key_never_reaches_answers_or_logs(caplog):
    def handler(request):
        raise httpx.ConnectError(f"could not reach {request.url}")

    out = await tool(handler).execute({})
    assert not out["ok"] and "[key]" in out["details"]
    assert "SECRETKEY" not in str(out)
    assert not [r for r in caplog.records if r.name.startswith("backend") and "SECRETKEY" in r.getMessage()]


@pytest.mark.asyncio
async def test_results_are_cited_once_and_drawn_on_the_globe():
    out = await serving(HEADER + ROWS).execute(ATHENS)
    sources = ConversationOrchestrator._extract_sources_from_output(None, "get_active_fires", out)
    assert [s.title for s in sources] == ["NASA FIRMS: 2 fire detections within 250 km of 38.00, 23.70"]

    show, focus = actions_for_tool_result("get_active_fires", ATHENS, out)
    assert [r["title"] for r in show["records"]] == ["Fire detection · 40 MW", "Fire detection · 5.5 MW"]
    assert len({r["id"] for r in show["records"]}) == 2
    assert (focus["type"], focus["latitude"], focus["longitude"]) == ("focus", 38.0, 23.7)
