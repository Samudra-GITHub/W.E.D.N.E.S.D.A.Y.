"""Lunar spacecraft positions from JPL Horizons (keyless), never estimated here.

Horizons is asked for the Moon as seen from each spacecraft: the sub-observer point is
then the spot on the Moon directly below the spacecraft, in Horizons' own Moon
body-fixed frame (east longitude), and the range minus the Moon's radius is the
altitude. No rotation model lives in this app.

Each request covers a window around now at a fixed step, cached, so the globe can
interpolate between real samples. When Horizons has no ephemeris for the current
time, the spacecraft is reported as untracked; nothing is extrapolated.

JPL's fair-use policy allows one request at a time, so spacecraft are never fetched in
parallel. A round has a time budget instead, and a failure is not retried for a minute.
"""

from __future__ import annotations

import asyncio
import math
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

import httpx

from backend.friday.config import settings
from backend.friday.moon.models import LunarMission, LunarObservation, LunarOrbit, LunarSpacecraft
from backend.friday.world.cache import WorldDataCache
from backend.friday.world.feed import UpstreamError, cached_fetch, raise_for_upstream
from schemas.contracts import ProviderStatus

PROVIDER = "JPL Horizons"
ATTRIBUTION = "Spacecraft ephemerides: NASA/JPL Horizons On-Line Ephemeris System"
MOON_RADIUS_KM = 1737.4
STEP_MINUTES = 2
# A window starts a little before its slot and runs well past the cache's lifetime, so
# a cached window always covers now.
WINDOW_BEFORE = timedelta(minutes=20)
WINDOW_AFTER = timedelta(minutes=150)
SLOT = timedelta(minutes=30)
ROUND_BUDGET_SECONDS = 30.0
RETRY_AFTER_SECONDS = 60.0

_MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], start=1)}
_ROW = re.compile(
    r"^\s*(\d{4})-(\w{3})-(\d{2}) (\d{2}):(\d{2})\s*,[^,]*,[^,]*,\s*(-?[\d.]+),\s*(-?[\d.]+),\s*([\d.E+\-]+),"
)
_NO_EPHEMERIS = re.compile(r"No ephemeris for (?:target|center)[^\n]*")
# Horizons can use only some spacecraft as the observing centre.
_NO_CENTER = re.compile(r"cannot find station file")

# Lunar spacecraft whose Horizons trajectories exist. Status is what the operator or
# the Horizons record says; this app can only show whether a current ephemeris exists.
SPACECRAFT: List[Tuple[int, LunarMission]] = [
    (-85, LunarMission(
        id="lro", name="Lunar Reconnaissance Orbiter", agency="NASA", mission_type="orbiter",
        launched="2009-06-18", status="operational",
        status_basis="NASA mission in lunar orbit; Horizons trajectory kept current (revised Oct 2026).",
        mission_url="https://science.nasa.gov/mission/lro/")),
    (-152, LunarMission(
        id="chandrayaan-2", name="Chandrayaan-2 Orbiter", agency="ISRO", mission_type="orbiter",
        launched="2019-07-22", status="operational",
        status_basis="ISRO orbiter in lunar orbit; Horizons trajectory kept current (revised Nov 2026).",
        mission_url="https://www.isro.gov.in/Chandrayaan2_home.html")),
    (-155, LunarMission(
        id="danuri", name="Danuri (KPLO)", agency="KARI", mission_type="orbiter",
        launched="2022-08-04", status="operational",
        status_basis="KARI orbiter in lunar orbit; Horizons trajectory kept current (revised Nov 2026).",
        mission_url="https://www.kari.re.kr/eng/sub03_07_01.do")),
    (-192, LunarMission(
        id="artemis-p1", name="ARTEMIS-P1 (THEMIS-B)", agency="NASA", mission_type="orbiter",
        launched="2007-02-17", status="operational",
        status_basis="In lunar orbit since 2011; Horizons trajectory kept current (revised Nov 2026).",
        mission_url="https://nssdc.gsfc.nasa.gov/nmc/spacecraft/display.action?id=2007-004B")),
    (-193, LunarMission(
        id="artemis-p2", name="ARTEMIS-P2 (THEMIS-C)", agency="NASA", mission_type="orbiter",
        launched="2007-02-17", status="operational",
        status_basis="In lunar orbit since 2011; Horizons trajectory kept current (revised Nov 2026).",
        mission_url="https://nssdc.gsfc.nasa.gov/nmc/spacecraft/display.action?id=2007-004C")),
    (-1176, LunarMission(
        id="capstone", name="CAPSTONE", agency="NASA", mission_type="orbiter",
        launched="2022-06-28", status="decommissioned",
        status_basis="Horizons record, 28 July 2026: completed NASA mission, no further trajectory updates.",
        mission_url="https://www.nasa.gov/directorates/spacetech/small_spacecraft/capstone")),
]


def _parse_time(m: re.Match) -> datetime:
    return datetime(int(m.group(1)), _MONTHS[m.group(2)], int(m.group(3)), int(m.group(4)), int(m.group(5)),
                    tzinfo=timezone.utc)


def _iso(t: datetime) -> str:
    return t.isoformat().replace("+00:00", "Z")


def parse_observer_table(result: str) -> List[LunarObservation]:
    """Rows between $$SOE and $$EOE: time, sub-observer longitude and latitude, range."""
    start, end = result.find("$$SOE"), result.find("$$EOE")
    if start < 0 or end < start:
        return []
    samples = []
    for line in result[start + 5:end].splitlines():
        m = _ROW.match(line)
        if not m:
            continue
        lon = float(m.group(6))
        if lon > 180:
            lon -= 360
        samples.append(LunarObservation(
            time_utc=_iso(_parse_time(m)),
            latitude=round(float(m.group(7)), 5),
            longitude=round(lon, 5),
            altitude_km=round(float(m.group(8)) - MOON_RADIUS_KM, 2),
        ))
    return samples


def sample_at(samples: List[LunarObservation], now: datetime) -> Optional[LunarObservation]:
    """The position now, between the two samples around it; None outside the sampled window."""
    if not samples:
        return None
    times = [datetime.fromisoformat(s.time_utc.replace("Z", "+00:00")) for s in samples]
    if not (times[0] <= now <= times[-1]):
        return None
    i = next(i for i, t in enumerate(times) if t >= now)
    if times[i] == now:
        return samples[i]
    a, b = samples[i - 1], samples[i]
    f = (now - times[i - 1]) / (times[i] - times[i - 1])

    def mix(p: float, q: float) -> float:
        return p + (q - p) * f

    # Between direction vectors, not angles, so the poles and 180 degrees need no special case.
    x, y, z = (mix(p, q) for p, q in zip(_direction(a), _direction(b)))
    return LunarObservation(
        time_utc=_iso(now.replace(microsecond=0)),
        latitude=round(math.degrees(math.atan2(z, math.hypot(x, y))), 5),
        longitude=round(math.degrees(math.atan2(y, x)), 5),
        altitude_km=round(mix(a.altitude_km, b.altitude_km), 2),
    )


def _direction(s: LunarObservation) -> Tuple[float, float, float]:
    lat, lon = math.radians(s.latitude), math.radians(s.longitude)
    return math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat)


def window_for(now: datetime) -> Tuple[datetime, datetime]:
    slot = now.replace(minute=(now.minute // 30) * 30, second=0, microsecond=0)
    return slot - WINDOW_BEFORE, slot + WINDOW_AFTER


class _NoSamples(UpstreamError):
    """Horizons answered, but with nothing usable for this spacecraft."""


class HorizonsProvider:
    def __init__(self, cache: Optional[WorldDataCache] = None, transport: Optional[httpx.AsyncBaseTransport] = None) -> None:
        self.cache = cache or WorldDataCache()
        self.transport = transport
        self._one_at_a_time = asyncio.Lock()
        # When to ask again after a failure: for one spacecraft, or for all of them (None).
        self._retry_at: Dict[Optional[int], float] = {}

    async def _ask(self, horizons_id: int, start: datetime, stop: datetime, deadline: float) -> Dict:
        async with self._one_at_a_time:
            clock = time.monotonic()
            if clock < max(self._retry_at.get(None, 0.0), self._retry_at.get(horizons_id, 0.0)):
                raise UpstreamError(ProviderStatus.PROVIDER_ERROR, f"{PROVIDER} failed a moment ago; it will be asked again shortly")
            if clock > deadline:
                raise UpstreamError(ProviderStatus.TIMEOUT, f"{PROVIDER} is answering slowly; this spacecraft is next")
            try:
                return await self._window(horizons_id, start, stop)
            except Exception as exc:
                # No samples is this spacecraft's problem; anything else is the service's.
                own = isinstance(exc, _NoSamples)
                self._retry_at[horizons_id if own else None] = time.monotonic() + RETRY_AFTER_SECONDS
                raise

    async def _window(self, horizons_id: int, start: datetime, stop: datetime) -> Dict:
        params = {
            "format": "json",
            "COMMAND": "'301'",
            "CENTER": f"'500@{horizons_id}'",
            "OBJ_DATA": "'NO'",
            "MAKE_EPHEM": "'YES'",
            "EPHEM_TYPE": "'OBSERVER'",
            "START_TIME": f"'{start:%Y-%m-%d %H:%M}'",
            "STOP_TIME": f"'{stop:%Y-%m-%d %H:%M}'",
            "STEP_SIZE": f"'{STEP_MINUTES}m'",
            "QUANTITIES": "'14,20'",
            "RANGE_UNITS": "'KM'",
            "ANG_FORMAT": "'DEG'",
            "CSV_FORMAT": "'YES'",
        }
        async with httpx.AsyncClient(transport=self.transport, timeout=settings.horizons_timeout_seconds) as client:
            resp = await client.get(settings.horizons_url, params=params, headers={"User-Agent": settings.osm_user_agent})
        raise_for_upstream(resp, PROVIDER)
        body = resp.json()
        result = body.get("result") or ""
        missing = _NO_EPHEMERIS.search(result) or _NO_EPHEMERIS.search(body.get("error") or "")
        samples = parse_observer_table(result)
        # A spacecraft Horizons can't observe from is a lasting answer, cached like data.
        unplaceable = not samples and bool(_NO_CENTER.search(result))
        if not samples and not missing and not unplaceable:
            raise _NoSamples(ProviderStatus.PROVIDER_ERROR, f"{PROVIDER} returned no samples: {(body.get('error') or result)[:160]}")
        return {
            "samples": [s.model_dump() for s in samples],
            "missing": missing.group(0).strip() if missing else None,
            "unplaceable": unplaceable,
        }

    async def track(self, now: Optional[datetime] = None) -> List[LunarSpacecraft]:
        """Every catalogued spacecraft, with its current ephemeris window when Horizons has one."""
        now = now or datetime.now(timezone.utc)
        start, stop = window_for(now)
        deadline = time.monotonic() + ROUND_BUDGET_SECONDS
        out = []
        for horizons_id, mission in SPACECRAFT:
            key = f"horizons:{horizons_id}:{start:%Y%m%d%H%M}"
            result = await cached_fetch(
                self.cache, key, settings.horizons_cache_ttl_seconds,
                lambda hid=horizons_id: self._ask(hid, start, stop, deadline), PROVIDER,
            )
            craft = LunarSpacecraft(**mission.model_dump(), horizons_id=horizons_id)
            data = result.data
            if data is None:
                craft.tracking = "unavailable"
                craft.tracking_details = (result.details or "Horizons did not answer")[:300]
            elif data.get("unplaceable"):
                craft.tracking = "unavailable"
                craft.tracking_details = f"{PROVIDER} cannot place this spacecraft in Moon-fixed coordinates"
            else:
                samples = [LunarObservation(**s) for s in data["samples"]]
                current = sample_at(samples, now)
                if current is None:
                    craft.tracking = "no_current_ephemeris"
                    craft.tracking_details = (data["missing"] or "Horizons has no samples covering the current time")[:300]
                else:
                    craft.tracking = "live"
                    craft.current = current
                    craft.orbit = LunarOrbit(
                        spacecraft_id=mission.id, step_seconds=STEP_MINUTES * 60, samples=samples,
                        source=PROVIDER,
                        source_url=f"https://ssd.jpl.nasa.gov/horizons/app.html#/?sstr={horizons_id}",
                        attribution=ATTRIBUTION, retrieved_at=result.retrieved_at,
                    )
                    if result.is_stale:
                        craft.tracking_details = "Cached ephemeris window; Horizons did not answer the latest request"
            out.append(craft)
        return out


# One for the whole app: the panel and the assistant share its cache and its one request at a time.
horizons_provider = HorizonsProvider()
