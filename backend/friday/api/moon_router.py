"""The Moon: the verified lunar catalog and current spacecraft ephemerides.

The catalog is local and published (NSSDCA, IAU/USGS). Spacecraft positions come from
JPL Horizons through this backend, cached; a spacecraft without a current ephemeris is
listed with the reason and has no position.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query

from backend.friday.moon.catalog import load_catalog
from backend.friday.moon.horizons import ATTRIBUTION, PROVIDER, HorizonsProvider
from backend.friday.world.feed import utc_now_iso

router = APIRouter(prefix="/moon", tags=["moon"])
horizons_provider = HorizonsProvider()


@router.get("/catalog")
async def moon_catalog(
    layer: Optional[str] = Query(default=None, pattern="^(landings|impacts)$"),
    agency: Optional[str] = Query(default=None, max_length=40),
    year_from: Optional[int] = Query(default=None, ge=1959, le=2100),
    year_to: Optional[int] = Query(default=None, ge=1959, le=2100),
) -> Dict[str, Any]:
    """Every catalogued landing and impact site, including those with no known location, and named features."""
    catalog = load_catalog()
    if year_from is not None and year_to is not None and year_to < year_from:
        raise HTTPException(status_code=422, detail="year_to is before year_from")
    sites = catalog.query(layer=layer, agency=agency, year_from=year_from, year_to=year_to)
    return {
        "retrieved_at": catalog.retrieved_at,
        "sources": catalog.sources,
        "agencies": catalog.agencies(),
        "sites": [s.model_dump(exclude_none=True) for s in sites],
        "features": [f.model_dump() for f in catalog.features],
    }


@router.get("/spacecraft")
async def moon_spacecraft() -> Dict[str, Any]:
    """Catalogued lunar spacecraft with a JPL Horizons ephemeris window around now, where one exists."""
    crafts = await horizons_provider.track()
    return {
        "provider": PROVIDER,
        "attribution": ATTRIBUTION,
        "retrieved_at": utc_now_iso(),
        "spacecraft": [c.model_dump(exclude_none=True) for c in crafts],
        "note": "Positions are JPL Horizons samples every 2 minutes, interpolated between samples on the Moon view.",
    }
