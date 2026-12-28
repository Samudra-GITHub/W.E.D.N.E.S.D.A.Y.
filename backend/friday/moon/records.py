"""Lunar catalog and tracking records in the shapes the Moon view draws (see earth/actions.py)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from backend.friday.moon.models import LunarFeature, LunarSite, LunarSpacecraft


def site_record(site: LunarSite) -> Optional[Dict[str, Any]]:
    """A site as the Moon draws it, or None when it has no published location."""
    if site.precision == "unknown" or site.latitude is None or site.longitude is None:
        return None
    record = {
        "id": site.id,
        "name": site.name,
        "kind": site.kind,
        "layers": list(site.layers),
        "mission_type": site.mission_type,
        "agency": site.agency,
        "date_utc": site.date_utc,
        "year": site.year,
        "latitude": site.latitude,
        "longitude": site.longitude,
        "precision": site.precision,
        "note": site.note,
        "source": site.source,
        "url": site.imagery_url or site.mission_url or site.source_url,
    }
    return {k: v for k, v in record.items() if v is not None}


def feature_record(feature: LunarFeature) -> Dict[str, Any]:
    return {
        "id": feature.id,
        "name": feature.name,
        "kind": feature.kind,
        "latitude": feature.latitude,
        "longitude": feature.longitude,
        "diameter_km": feature.diameter_km,
        "source": feature.source,
    }


def spacecraft_record(craft: LunarSpacecraft) -> Optional[Dict[str, Any]]:
    """A tracked spacecraft with its ephemeris samples; None when there is no current ephemeris."""
    if craft.tracking != "live" or craft.orbit is None or len(craft.orbit.samples) < 2:
        return None
    return {
        "id": craft.id,
        "name": craft.name,
        "agency": craft.agency,
        "status": craft.status,
        "source": craft.orbit.source,
        "samples": [
            {"t": s.time_utc, "latitude": s.latitude, "longitude": s.longitude, "altitude_km": s.altitude_km}
            for s in craft.orbit.samples
        ],
    }


def site_summary(site: LunarSite) -> Dict[str, Any]:
    """What the assistant reads about a site: everything except bulky provenance repeats."""
    summary = {
        "id": site.id,
        "name": site.name,
        "kind": site.kind,
        "mission_type": site.mission_type,
        "agency": site.agency,
        "date_utc": site.date_utc,
        "year": site.year,
        "latitude": site.latitude,
        "longitude": site.longitude,
        "precision": site.precision,
        "note": site.note,
        "url": site.imagery_url or site.mission_url,
    }
    return {k: v for k, v in summary.items() if v is not None}


def drawable(records: List[Optional[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    return [r for r in records if r]
