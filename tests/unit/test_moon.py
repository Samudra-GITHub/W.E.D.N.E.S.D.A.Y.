"""Lunar intelligence: the catalog, Horizons tracking, the Moon contract, and Ask the Moon."""

import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.friday.api import moon_router as moon_module
from backend.friday.conversation.orchestrator import ConversationOrchestrator
from backend.friday.earth.actions import actions_for_tool_result, validate_action
from backend.friday.models.base import BaseModelAdapter, ModelResponse
from backend.friday.moon.catalog import load_catalog
from backend.friday.moon.horizons import HorizonsProvider, parse_observer_table, sample_at, window_for
from backend.friday.moon.models import LunarImpactSite, LunarLandingSite, LunarSite
from backend.friday.moon.records import site_record, spacecraft_record
from backend.friday.policy.broker import CapabilityBroker
from backend.friday.tools.moon_tools import ControlMoonTool, GetLunarSitesTool, GetLunarSpacecraftTool
from backend.friday.tools.registry import ToolRegistry
from backend.friday.world.cache import WorldDataCache
from schemas.contracts import ConversationRequest, PermissionType, SessionPolicy

NOW = datetime(2026, 11, 4, 0, 5, tzinfo=timezone.utc)


# ---- The catalog ------------------------------------------------------------------

def _site(name):
    return next(s for s in load_catalog().sites if s.name == name)


def test_the_catalog_carries_published_coordinates_unchanged():
    # NSSDCA (Wagner et al. 2017, LROC): Apollo 11 LM at 0.67416 N, 23.47314 E.
    apollo = _site("Apollo 11 LM descent stage")
    assert (apollo.latitude, apollo.longitude) == (0.67416, 23.47314)
    assert apollo.precision == "confirmed" and apollo.kind == "crewed_landing"
    # East-positive 206.0148 in the table is 153.9852 W.
    assert _site("Chang'e 6").longitude == pytest.approx(-153.9852)


def test_every_record_is_attributed_and_dated():
    catalog = load_catalog()
    for record in [*catalog.sites, *catalog.features]:
        assert record.source and record.attribution and record.retrieved_at == catalog.retrieved_at
    assert catalog.sources[0]["url"].startswith("https://nssdc.gsfc.nasa.gov/")


def test_every_located_site_can_be_drawn():
    # The Moon view refuses links that aren't https, and with them the whole site.
    records = [r for r in map(site_record, load_catalog().sites) if r]
    assert len(records) == 78
    for r in records:
        validate_action({"type": "show_moon_sites", "sites": [r]})
        assert r["url"].startswith("https://"), r["name"]
    with pytest.raises(ValueError):
        validate_action({"type": "show_moon_sites", "sites": [{**records[0], "url": "http://example.org/"}]})


def test_precision_follows_the_source_and_unknown_sites_are_never_drawn():
    catalog = load_catalog()
    assert _site("Luna 9").precision == "uncertain", "LROC shows the published Luna 9 site is wrong"
    assert _site("Luna 2").precision == "approximate"
    unknown = [s for s in catalog.sites if s.precision == "unknown"]
    assert unknown and all(s.latitude is None for s in unknown)
    assert all(site_record(s) is None for s in unknown)
    assert {s.precision for s in catalog.sites} == {"confirmed", "approximate", "uncertain", "unknown"}


def test_a_crashed_landing_is_both_a_landing_attempt_and_an_impact():
    luna25 = _site("Luna 25")
    assert luna25.kind == "failed_landing" and luna25.layers == ["landings", "impacts"]
    landings = {s.name for s in load_catalog().landing_sites()}
    impacts = {s.name for s in load_catalog().impact_sites()}
    assert "Luna 25" in landings and "Luna 25" in impacts
    assert "Apollo 13 S-IVB" in impacts and "Apollo 13 S-IVB" not in landings


def test_typed_sites_refuse_the_wrong_kind_and_coordinates_without_precision():
    base = _site("Apollo 13 S-IVB").model_dump()
    with pytest.raises(ValidationError):
        LunarLandingSite(**base)
    assert LunarImpactSite(**base).kind == "disposal_impact"
    with pytest.raises(ValidationError):
        LunarSite(**{**base, "precision": "unknown"})
    with pytest.raises(ValidationError):
        LunarSite(**{**base, "latitude": None, "longitude": None})


def test_queries_filter_by_agency_year_and_layer():
    catalog = load_catalog()
    cnsa = catalog.query(agency="cnsa", layer="landings")
    assert cnsa and all(s.agency == "CNSA" for s in cnsa)
    apollo_era = catalog.query(year_from=1969, year_to=1972, kinds=["crewed_landing"])
    assert [s.name for s in apollo_era][0] == "Apollo 11 LM descent stage" and len(apollo_era) == 6
    years = [s.year for s in catalog.query()]
    dated = [y for y in years if y is not None]
    assert dated == sorted(dated) and years[len(dated):] == [None] * (len(years) - len(dated)), "undated last"


# ---- Horizons -----------------------------------------------------------------------

def _table(*rows):
    body = "\n".join(f" {t}, , , {lon},  {lat},  {rng},  0.01," for t, lon, lat, rng in rows)
    return f"header\n$$SOE\n{body}\n$$EOE\nfooter"


def test_observer_rows_become_moon_fixed_samples():
    samples = parse_observer_table(_table(
        ("2026-Nov-04 00:00", "151.154240", "83.115354", "1.8173082397E+03"),
        ("2026-Nov-04 00:02", "215.683936", "56.662036", "1.8296240087E+03"),
    ))
    assert samples[0].time_utc == "2026-11-04T00:00:00Z"
    assert samples[0].altitude_km == pytest.approx(1817.31 - 1737.4, abs=0.01)
    assert samples[1].longitude == pytest.approx(215.683936 - 360)


def test_a_position_is_only_given_inside_the_sampled_window():
    samples = parse_observer_table(_table(
        ("2026-Nov-04 00:00", "10", "0", "1837.4"), ("2026-Nov-04 00:10", "20", "0", "1837.4"),
    ))
    assert sample_at(samples, datetime(2026, 11, 4, 0, 4, tzinfo=timezone.utc)).longitude == pytest.approx(14, abs=0.02)
    assert sample_at(samples, datetime(2026, 11, 4, 0, 10, tzinfo=timezone.utc)) == samples[1]
    assert sample_at(samples, datetime(2026, 11, 4, 0, 30, tzinfo=timezone.utc)) is None
    start, stop = window_for(NOW)
    assert start < NOW < stop


def _horizons(handler):
    return HorizonsProvider(cache=WorldDataCache(), transport=httpx.MockTransport(handler))


def _answer(request):
    center = request.url.params["CENTER"]
    assert request.url.params["COMMAND"] == "'301'", "the Moon is the target; the spacecraft observes it"
    if center == "'500@-85'":
        # Samples across whatever window was asked for, every 10 minutes.
        start = datetime.strptime(request.url.params["START_TIME"].strip("'"), "%Y-%m-%d %H:%M")
        rows = [((start + timedelta(minutes=10 * i)).strftime("%Y-%b-%d %H:%M"), str(10 + i), "5", "1837.4")
                for i in range(18)]
        return httpx.Response(200, json={"result": _table(*rows)})
    if center == "'500@-192'":
        return httpx.Response(200, json={"result": 'getbody() cannot find station file "OBSCODE.-192" for center.'})
    return httpx.Response(200, json={"result": 'No ephemeris for center "X (spacecraft)" after A.D. 2026-AUG-14'})


async def test_tracking_reports_live_positions_and_honest_gaps():
    crafts = {c.id: c for c in await _horizons(_answer).track(NOW)}
    assert crafts["lro"].tracking == "live" and crafts["lro"].current.altitude_km == pytest.approx(100.0)
    assert crafts["artemis-p1"].tracking == "unavailable" and crafts["artemis-p1"].current is None
    assert crafts["capstone"].tracking == "no_current_ephemeris" and crafts["capstone"].status == "decommissioned"
    assert spacecraft_record(crafts["capstone"]) is None
    assert len(spacecraft_record(crafts["lro"])["samples"]) == 18


async def test_an_unreachable_horizons_gives_no_positions():
    def down(request):
        raise httpx.ConnectError("no route")
    crafts = await _horizons(down).track(NOW)
    assert all(c.tracking == "unavailable" and c.current is None for c in crafts)


def test_a_position_between_samples_crosses_180_degrees_the_short_way():
    samples = parse_observer_table(_table(
        ("2026-Nov-04 00:00", "178", "0", "1837.4"), ("2026-Nov-04 00:02", "182", "0", "1857.4"),
    ))
    now = sample_at(samples, datetime(2026, 11, 4, 0, 1, tzinfo=timezone.utc))
    assert abs(now.longitude) == pytest.approx(180) and now.altitude_km == pytest.approx(110)
    assert now.time_utc == "2026-11-04T00:01:00Z"


async def test_a_failing_horizons_is_asked_once_not_once_per_spacecraft():
    asked = []

    def slow(request):
        asked.append(request)
        raise httpx.ReadTimeout("slow", request=request)
    provider = _horizons(slow)
    await provider.track(NOW)
    crafts = await provider.track(NOW)
    assert len(asked) == 1 and all(c.tracking == "unavailable" for c in crafts)


async def test_horizons_gets_one_request_at_a_time():
    active = peak = 0

    async def handler(request):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0)
        active -= 1
        return _answer(request)
    provider = _horizons(handler)
    await asyncio.gather(provider.track(NOW), provider.track(NOW + timedelta(hours=1)))
    assert peak == 1


async def test_the_spacecraft_tool_returns_only_real_positions():
    out = await GetLunarSpacecraftTool(provider=_horizons(_answer)).execute({})
    positions = {c["id"]: c["now"] for c in out["spacecraft"]}
    assert positions["lro"] and positions["capstone"] is None and out["tracked"] == 1


# ---- The contract -----------------------------------------------------------------

def _sample(t, lon):
    return {"t": t, "latitude": 0, "longitude": lon, "altitude_km": 100}


@pytest.mark.parametrize("action", [
    {"type": "set_body", "body": "moon"},
    {"type": "moon_preset", "preset": "lunar_south_pole"},
    {"type": "moon_focus", "latitude": -89.67, "longitude": 129.78, "range": "local"},
    {"type": "moon_layer", "layer": "impacts", "enabled": False},
    {"type": "select_moon", "id": "nssdca:luna-9"},
    {"type": "show_moon_spacecraft", "spacecraft": [
        {"id": "lro", "name": "LRO", "agency": "NASA", "status": "operational", "source": "JPL Horizons",
         "samples": [_sample("2026-11-04T00:00:00Z", 1), _sample("2026-11-04T00:02:00Z", 2)]}]},
])
def test_moon_actions_are_accepted(action):
    assert validate_action(action)["type"] == action["type"]


@pytest.mark.parametrize("action", [
    {"type": "set_body", "body": "mars"},
    {"type": "moon_preset", "preset": "dark_side"},
    {"type": "moon_layer", "layer": "everything", "enabled": True},
    {"type": "moon_focus", "latitude": 95, "longitude": 0},
    {"type": "select_moon", "id": "nssdca:luna-9", "script": "alert(1)"},
    # One sample is not an ephemeris; nothing may be drawn from it.
    {"type": "show_moon_spacecraft", "spacecraft": [
        {"id": "lro", "name": "LRO", "agency": "NASA", "status": "operational", "source": "JPL Horizons",
         "samples": [_sample("2026-11-04T00:00:00Z", 1)]}]},
    # A site without a published location can't be drawn.
    {"type": "show_moon_sites", "sites": [{"id": "x", "name": "Luna 10", "kind": "disposal_impact",
     "layers": ["impacts"], "mission_type": "orbiter", "agency": "USSR", "latitude": 0, "longitude": 0,
     "precision": "unknown", "source": "NSSDCA"}]},
])
def test_moon_actions_outside_the_contract_are_refused(action):
    with pytest.raises(ValueError):
        validate_action(action)


def test_every_drawable_catalog_site_fits_the_contract():
    sites = [r for r in (site_record(s) for s in load_catalog().sites) if r]
    assert validate_action({"type": "show_moon_sites", "sites": sites})["sites"][0]["source"] == "NSSDCA"


# ---- Ask the Moon -------------------------------------------------------------------

async def test_site_lookups_show_only_what_the_catalog_returned():
    out = await GetLunarSitesTool().execute({"name": "Apollo 11 LM descent"})
    assert out["count"] == 1
    actions = actions_for_tool_result("get_lunar_sites", {}, out)
    assert [a["type"] for a in actions] == ["set_body", "show_moon_sites", "select_moon"]
    assert actions[1]["sites"][0]["latitude"] == 0.67416


async def test_a_reversed_year_range_is_an_error_not_an_empty_answer():
    with pytest.raises(ValueError, match="before"):
        await GetLunarSitesTool().execute({"year_from": 2000, "year_to": 1990})


def test_nasa_missions_named_lunar_are_not_soviet():
    named = {s.name: s.agency for s in load_catalog().sites if s.name.startswith("Lun")}
    assert {a for n, a in named.items() if n.startswith("Lunar ")} == {"NASA"}
    assert {a for n, a in named.items() if not n.startswith("Lunar ")} == {"USSR", "Roscosmos"}


async def test_sites_without_a_location_reach_the_model_but_not_the_moon():
    out = await GetLunarSitesTool().execute({"kind": "failed_landing"})
    unlocated = [s["name"] for s in out["sites"] if s["precision"] == "unknown"]
    drawn = [s["name"] for s in actions_for_tool_result("get_lunar_sites", {}, out)[1]["sites"]]
    assert unlocated and not set(unlocated) & set(drawn)
    assert len(drawn) + len(unlocated) == out["count"]


def test_control_moon_puts_the_moon_on_screen_before_moving_it():
    assert ControlMoonTool.build_action({"action": "show_earth"}) == {"type": "set_body", "body": "earth"}
    with pytest.raises(ValueError):
        ControlMoonTool.build_action({"action": "moon_preset", "preset": "mars"})
    with pytest.raises(ValueError):
        ControlMoonTool.build_action({"action": "run_script"})


class Scripted(BaseModelAdapter):
    def __init__(self, responses):
        self.responses = list(responses)

    async def is_available(self):
        return True

    async def chat(self, messages, tools=None):
        return self.responses.pop(0) if self.responses else ModelResponse(content="Done.")


def _call(name, args):
    return ModelResponse(content="", tool_calls=[{"function": {"name": name, "arguments": args}}])


def _orchestrator(responses, permissions):
    registry = ToolRegistry()
    registry.register(ControlMoonTool())
    registry.register(GetLunarSitesTool())
    broker = CapabilityBroker(registry=registry, session_policy=SessionPolicy(allowed_permissions=permissions, allowed_workspace_root="."))
    return ConversationOrchestrator(model_adapter=Scripted(responses), registry=registry, broker=broker)


async def test_a_moon_turn_returns_validated_requests_through_the_same_orchestrator():
    orch = _orchestrator(
        [_call("control_moon", {"action": "moon_preset", "preset": "far_side"}), ModelResponse(content="Asked.")],
        {PermissionType.EARTH_VIEW},
    )
    resp = await orch.execute_turn(ConversationRequest(message="Show me the far side of the Moon"))
    assert resp.earth_actions == [{"type": "set_body", "body": "moon"}, {"type": "moon_preset", "preset": "far_side"}]


async def test_a_second_lookup_in_a_turn_keeps_the_first_ones_sites():
    orch = _orchestrator(
        [_call("get_lunar_sites", {"name": "Vikram"}), _call("get_lunar_sites", {"name": "Beresheet"}), ModelResponse(content="Ok.")],
        {PermissionType.WORLD_READ},
    )
    resp = await orch.execute_turn(ConversationRequest(message="Where are Vikram and Beresheet?"))
    shown = [a["sites"] for a in resp.earth_actions if a["type"] == "show_moon_sites"]
    assert [s["name"] for s in shown[-1]] == ["Vikram", "Beresheet"]


async def test_lunar_lookups_need_world_read():
    orch = _orchestrator(
        [_call("get_lunar_sites", {"agency": "NASA"}), ModelResponse(content="Ok.")],
        {PermissionType.EARTH_VIEW},
    )
    resp = await orch.execute_turn(ConversationRequest(message="Where did NASA land?"))
    assert resp.earth_actions == []
    assert resp.tool_calls[0].allowed is False


# ---- The API ------------------------------------------------------------------------

def _client():
    from fastapi import FastAPI
    app = FastAPI()
    app.include_router(moon_module.router, prefix="/api")
    return TestClient(app)


def test_the_catalog_endpoint_lists_sources_and_filters():
    res = _client().get("/api/moon/catalog", params={"layer": "landings", "agency": "ISRO"})
    body = res.json()
    assert res.status_code == 200 and body["sources"][0]["name"] == "NSSDCA"
    assert {s["name"] for s in body["sites"]} == {"Vikram", "Chandrayaan 3"}
    assert _client().get("/api/moon/catalog", params={"year_from": 2000, "year_to": 1990}).status_code == 422


def test_the_spacecraft_endpoint_reports_each_spacecraft(monkeypatch):
    monkeypatch.setattr(moon_module, "horizons_provider", _horizons(_answer))
    body = _client().get("/api/moon/spacecraft").json()
    tracking = {c["id"]: c["tracking"] for c in body["spacecraft"]}
    assert tracking["capstone"] == "no_current_ephemeris" and body["provider"] == "JPL Horizons"
