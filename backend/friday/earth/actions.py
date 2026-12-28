"""Earth actions: the only way the assistant can change what the Earth screen shows.

Every action is a fixed, typed shape with bounded values. Nothing here carries code,
URLs, or free-form commands, and the frontend validates each action again before
running it. An action is a request: the Earth screen reports whether it applied it,
and only that report may be described as done.

Records are the shared model for anything drawn on the globe from real data:
earthquakes, natural events, disaster alerts, aircraft, and the like.
"""

from __future__ import annotations

import re
from typing import Annotated, Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from backend.friday.moon.catalog import load_catalog
from backend.friday.moon.records import drawable, site_record

Preset = Literal["global", "continent", "regional", "local", "street"]
Layer = Literal["earthquakes", "flights", "satellites", "military", "vessels", "fires", "cyclones", "weather"]
RecordCategory = Literal["earthquake", "event", "disaster", "aircraft", "weather", "place"]

MAX_RECORDS = 500
MAX_ACTIONS = 12

# The Moon, drawn by its own viewer in the same Earth app.
Body = Literal["earth", "moon"]
MoonPreset = Literal[
    "global_moon", "near_side", "far_side", "north_pole", "south_pole",
    "apollo_region", "lunar_south_pole", "spacecraft_tracking", "impact_sites",
]
MoonLayer = Literal["landings", "impacts", "spacecraft", "features"]
MoonRange = Literal["global", "regional", "local"]
MAX_MOON_SITES = 200
MAX_MOON_FEATURES = 200
MAX_MOON_SPACECRAFT = 12
MAX_MOON_SAMPLES = 240


class EarthRecord(BaseModel):
    """One real thing at one place, as the globe draws it. Built only from provider data."""

    model_config = {"extra": "forbid"}

    id: str = Field(..., min_length=1, max_length=120)
    category: RecordCategory
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    title: str = Field(..., max_length=200)
    time_utc: Optional[str] = Field(default=None, max_length=40)
    magnitude: Optional[float] = Field(default=None, ge=-2, le=11)
    source: str = Field(..., max_length=80)
    url: Optional[str] = Field(default=None, max_length=500)


class _Action(BaseModel):
    model_config = {"extra": "forbid"}


class SetPreset(_Action):
    type: Literal["set_preset"]
    preset: Preset


class FocusOn(_Action):
    type: Literal["focus"]
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    preset: Preset = "regional"
    label: Optional[str] = Field(default=None, max_length=120)


class FocusUser(_Action):
    """Fly to the user's own position, using the location mode they chose. The model never sees it."""

    type: Literal["focus_user"]


class ReturnGlobal(_Action):
    type: Literal["return_global"]


class SetLayer(_Action):
    type: Literal["set_layer"]
    layer: Layer
    enabled: bool


class ShowRecords(_Action):
    """Draw these records, replacing what the same group drew before. An empty list clears the group."""

    type: Literal["show_records"]
    records: List[EarthRecord] = Field(..., max_length=MAX_RECORDS)
    group: Literal["ask", "time", "compare", "investigate", "pulse"] = "ask"
    label: Optional[str] = Field(default=None, max_length=120)


class SelectRecord(_Action):
    type: Literal["select_record"]
    id: str = Field(..., min_length=1, max_length=120)


class SelectTracked(_Action):
    """Follow an aircraft or satellite the Earth screen is already tracking from its own feeds."""

    type: Literal["select_aircraft", "select_satellite"]
    query: str = Field(..., min_length=1, max_length=40, pattern=r"^[A-Za-z0-9 ()/.\-]+$")


class ClearSelection(_Action):
    type: Literal["clear_selection"]


class SetBody(_Action):
    """Show the Earth or the Moon."""

    type: Literal["set_body"]
    body: Body


class SetMoonPreset(_Action):
    type: Literal["moon_preset"]
    preset: MoonPreset


class MoonFocus(_Action):
    type: Literal["moon_focus"]
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    range: MoonRange = "regional"
    label: Optional[str] = Field(default=None, max_length=120)


class SetMoonLayer(_Action):
    type: Literal["moon_layer"]
    layer: MoonLayer
    enabled: bool


class MoonSiteRecord(BaseModel):
    """A catalogued landing or impact site, as the Moon draws it. Only located sites are drawn."""

    model_config = {"extra": "forbid"}

    id: str = Field(..., min_length=1, max_length=80)
    name: str = Field(..., max_length=80)
    kind: Literal["soft_landing", "crewed_landing", "rover", "failed_landing", "impactor", "disposal_impact"]
    layers: List[Literal["landings", "impacts"]] = Field(..., min_length=1, max_length=2)
    mission_type: Literal["lander", "impactor", "orbiter", "stage"]
    agency: str = Field(..., max_length=40)
    date_utc: Optional[str] = Field(default=None, max_length=10)
    year: Optional[int] = Field(default=None, ge=1959, le=2100)
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    precision: Literal["confirmed", "approximate", "uncertain"]
    note: Optional[str] = Field(default=None, max_length=300)
    source: str = Field(..., max_length=80)
    url: Optional[str] = Field(default=None, max_length=500, pattern="^https://")


class MoonFeatureRecord(BaseModel):
    model_config = {"extra": "forbid"}

    id: str = Field(..., min_length=1, max_length=40)
    name: str = Field(..., max_length=80)
    kind: Literal["mare", "oceanus", "crater"]
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    diameter_km: float = Field(..., ge=0, le=5000)
    source: str = Field(..., max_length=80)


class MoonSample(BaseModel):
    model_config = {"extra": "forbid"}

    t: str = Field(..., max_length=25)
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    altitude_km: float = Field(..., ge=-10, le=500000)


class MoonSpacecraftRecord(BaseModel):
    """A spacecraft with real ephemeris samples. Without samples it isn't drawn at all."""

    model_config = {"extra": "forbid"}

    id: str = Field(..., min_length=1, max_length=40)
    name: str = Field(..., max_length=80)
    agency: str = Field(..., max_length=40)
    status: Literal["operational", "in_transit", "decommissioned", "historical", "unknown"]
    source: str = Field(..., max_length=80)
    samples: List[MoonSample] = Field(..., min_length=2, max_length=MAX_MOON_SAMPLES)


class ShowMoonSites(_Action):
    type: Literal["show_moon_sites"]
    sites: List[MoonSiteRecord] = Field(..., max_length=MAX_MOON_SITES)
    group: Literal["catalog", "ask"] = "catalog"


class ShowMoonFeatures(_Action):
    type: Literal["show_moon_features"]
    features: List[MoonFeatureRecord] = Field(..., max_length=MAX_MOON_FEATURES)


class ShowMoonSpacecraft(_Action):
    type: Literal["show_moon_spacecraft"]
    spacecraft: List[MoonSpacecraftRecord] = Field(..., max_length=MAX_MOON_SPACECRAFT)


class SelectMoon(_Action):
    """Select a lunar site, feature or spacecraft already on the Moon; spacecraft are followed."""

    type: Literal["select_moon"]
    id: str = Field(..., min_length=1, max_length=80)


EarthAction = Annotated[
    Union[
        SetPreset, FocusOn, FocusUser, ReturnGlobal, SetLayer, ShowRecords, SelectRecord, SelectTracked, ClearSelection,
        SetBody, SetMoonPreset, MoonFocus, SetMoonLayer, ShowMoonSites, ShowMoonFeatures, ShowMoonSpacecraft, SelectMoon,
    ],
    Field(discriminator="type"),
]
_ADAPTER = TypeAdapter(EarthAction)


def validate_action(data: Any) -> Dict[str, Any]:
    """Validate one action, returning its plain dict form. Raises ValueError if it isn't allowed."""
    try:
        return _ADAPTER.validate_python(data).model_dump(exclude_none=True)
    except ValidationError as exc:
        raise ValueError(f"Not a valid Earth action: {exc.errors()[0].get('msg', 'invalid')}") from exc


def _record(**fields: Any) -> Optional[Dict[str, Any]]:
    try:
        return EarthRecord(**fields).model_dump(exclude_none=True)
    except (ValidationError, TypeError):
        return None


def _records_from_output(tool_name: str, output: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Optional[Dict[str, Any]]] = []
    if tool_name == "get_earthquakes":
        for q in output.get("earthquakes", []):
            out.append(_record(
                id=f"usgs:{q.get('id')}", category="earthquake", latitude=q.get("latitude"),
                longitude=q.get("longitude"), title=q.get("title") or q.get("place") or "Earthquake",
                time_utc=q.get("time_utc"), magnitude=q.get("magnitude"), source="USGS", url=q.get("url"),
            ))
    elif tool_name == "get_natural_events":
        for e in output.get("events", []):
            out.append(_record(
                id=f"eonet:{e.get('id')}", category="event", latitude=e.get("latitude"),
                longitude=e.get("longitude"), title=e.get("title") or "Natural event",
                time_utc=e.get("timestamp_utc"), source="NASA EONET", url=e.get("source_url"),
            ))
    elif tool_name == "get_disaster_alerts":
        for d in output.get("disasters", []):
            out.append(_record(
                id=f"gdacs:{d.get('id')}", category="disaster", latitude=d.get("latitude"),
                longitude=d.get("longitude"), title=d.get("title") or "Disaster alert",
                time_utc=d.get("timestamp_utc"), source="GDACS", url=d.get("url"),
            ))
    elif tool_name == "get_active_fires":
        for f in output.get("fires", []):
            power = f" · {f['frp_mw']:g} MW" if f.get("frp_mw") is not None else ""
            out.append(_record(
                id=f"firms:{f.get('satellite')}:{f.get('latitude')},{f.get('longitude')}:{f.get('acquired_utc')}",
                category="event", latitude=f.get("latitude"), longitude=f.get("longitude"),
                title=f"Fire detection{power}", time_utc=f.get("acquired_utc"), source="NASA FIRMS",
            ))
    elif tool_name == "get_aircraft_nearby":
        for f in output.get("flights", []):
            label = (f.get("callsign") or f.get("registration") or f.get("hex") or "").strip()
            out.append(_record(
                id=f"adsb:{f.get('hex')}", category="aircraft", latitude=f.get("latitude"),
                longitude=f.get("longitude"), title=label or "Aircraft", source="adsb.lol",
            ))
    elif tool_name == "get_weather":
        w = output.get("weather") or {}
        out.append(_record(
            id=f"weather:{w.get('latitude')},{w.get('longitude')}", category="weather",
            latitude=w.get("latitude"), longitude=w.get("longitude"),
            title=" · ".join(str(x) for x in [w.get("location_name"), w.get("condition"),
                             f"{w.get('temperature_c')} °C" if w.get("temperature_c") is not None else None] if x),
            time_utc=w.get("source_time_utc"), source="Open-Meteo",
        ))
    return [r for r in out if r][:MAX_RECORDS]


_LAYER_FOR_TOOL = {"get_earthquakes": "earthquakes", "get_aircraft_nearby": "flights"}


def _moon_actions(tool_name: str, output: Dict[str, Any]) -> List[Dict[str, Any]]:
    if tool_name == "get_lunar_sites":
        # The model reads short summaries; the Moon gets the full catalog record for each.
        catalog = load_catalog()
        sites = drawable([site_record(catalog.find(s["id"])) for s in output.get("sites") or []])
        actions: List[Dict[str, Any]] = [
            {"type": "set_body", "body": "moon"},
            {"type": "show_moon_sites", "group": "ask", "sites": sites[:MAX_MOON_SITES]},
        ]
        if len(sites) == 1:
            actions.append({"type": "select_moon", "id": sites[0]["id"]})
        return actions
    if tool_name == "get_lunar_spacecraft":
        # Positions reach the Moon view from the tracking feed it already loads; this pulls back and shows them.
        return [{"type": "set_body", "body": "moon"}, {"type": "moon_preset", "preset": "spacecraft_tracking"}]
    return []


def combine_moon_sites(actions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Each lookup in a turn adds to the sites already asked for; the Moon view replaces them otherwise."""
    seen: Dict[str, Dict[str, Any]] = {}
    out = []
    for action in actions:
        if action["type"] == "show_moon_sites":
            seen.update({s["id"]: s for s in action["sites"]})
            action = {**action, "sites": list(seen.values())[:MAX_MOON_SITES]}
        out.append(action)
    return out


def actions_for_tool_result(tool_name: str, arguments: Dict[str, Any], output: Any) -> List[Dict[str, Any]]:
    """The globe's response to a successful read tool, built only from the records it returned."""
    if not isinstance(output, dict) or not output.get("ok"):
        return []
    actions: List[Dict[str, Any]] = _moon_actions(tool_name, output)
    layer = _LAYER_FOR_TOOL.get(tool_name)
    if layer:
        actions.append({"type": "set_layer", "layer": layer, "enabled": True})
    records = _records_from_output(tool_name, output)
    if records:
        actions.append({"type": "show_records", "records": records, "label": tool_name.replace("_", " ")})
        if tool_name in ("get_weather", "get_aircraft_nearby"):
            first = records[0]
            preset = "local" if tool_name == "get_weather" else "regional"
            actions.append({"type": "focus", "latitude": first["latitude"], "longitude": first["longitude"], "preset": preset})
        elif tool_name == "get_active_fires" and arguments.get("latitude") is not None:
            actions.append({"type": "focus", "latitude": arguments["latitude"], "longitude": arguments["longitude"], "preset": "regional"})
        elif len(records) == 1:
            actions.append({"type": "select_record", "id": records[0]["id"]})
    valid = []
    for action in actions:
        try:
            valid.append(validate_action(action))
        except ValueError:
            continue
    return valid


# "M 5.2 - 14 km W of Pisco, Peru", as USGS titles and model answers write an earthquake.
_QUAKE_MENTION = re.compile(r"\bM\s?(\d{1,2}(?:\.\d)?)\s*[-\u2013\u2014]\s*([^\n*|\]\[]+)")


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9.]+", " ", text.lower()).strip()


def unmatched_record_mentions(answer: str, actions: List[Dict[str, Any]]) -> List[str]:
    """Earthquakes the answer names that are not among the records the tools returned.

    A small local model can write a convincing record that no source gave it. This
    check is deterministic: a mention counts only if its magnitude and place match a
    record's title.
    """
    titles = [
        _plain(r.get("title", ""))
        for a in actions
        if a.get("type") == "show_records"
        for r in a.get("records", [])
    ]
    if not titles:
        return []
    unmatched: List[str] = []
    for magnitude, place in _QUAKE_MENTION.findall(answer):
        mention = f"M {magnitude} - {place.strip()}"
        plain = _plain(mention)
        if not any(plain in title or title in plain for title in titles) and mention not in unmatched:
            unmatched.append(mention)
    return unmatched
