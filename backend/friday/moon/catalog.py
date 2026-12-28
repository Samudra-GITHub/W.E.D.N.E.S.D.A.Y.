"""The lunar catalog: published landing, impact and feature records, read from one file.

`data/lunar_catalog.json` is built by `scripts/build_lunar_catalog.py` from saved copies
of NSSDCA's table of anthropogenic lunar sites and the IAU/USGS gazetteer. Every record
is validated when the catalog loads, so a malformed file fails loudly instead of
drawing something wrong.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from backend.friday.moon.models import (
    IMPACT_KINDS,
    LANDING_KINDS,
    LunarFeature,
    LunarImpactSite,
    LunarLandingSite,
    LunarSite,
)

CATALOG_PATH = Path(__file__).resolve().parent / "data" / "lunar_catalog.json"
MAX_RESULTS = 200


class LunarCatalog:
    def __init__(self, raw: Dict) -> None:
        self.retrieved_at: str = raw["retrieved_at"]
        self.sources: List[Dict] = raw["sources"]
        self.sites: List[LunarSite] = [LunarSite(**s) for s in raw["sites"]]
        self.features: List[LunarFeature] = [LunarFeature(**f) for f in raw["features"]]
        ids = [s.id for s in self.sites] + [f.id for f in self.features]
        if len(ids) != len(set(ids)):
            raise ValueError("Lunar catalog ids are not unique")

    def landing_sites(self) -> List[LunarLandingSite]:
        return [LunarLandingSite(**s.model_dump()) for s in self.sites if s.kind in LANDING_KINDS]

    def impact_sites(self) -> List[LunarImpactSite]:
        return [LunarImpactSite(**s.model_dump()) for s in self.sites if s.kind in IMPACT_KINDS]

    def find(self, record_id: str) -> Optional[LunarSite | LunarFeature]:
        for record in [*self.sites, *self.features]:
            if record.id == record_id:
                return record
        return None

    def query(
        self,
        *,
        layer: Optional[str] = None,
        kinds: Optional[Iterable[str]] = None,
        mission_types: Optional[Iterable[str]] = None,
        agency: Optional[str] = None,
        year_from: Optional[int] = None,
        year_to: Optional[int] = None,
        name: Optional[str] = None,
        located_only: bool = False,
        limit: int = MAX_RESULTS,
    ) -> List[LunarSite]:
        """Sites matching every filter given, in date order. Filters left out match everything."""
        kinds = set(kinds or [])
        mission_types = set(mission_types or [])
        agency_key = agency.strip().lower() if agency else None
        name_key = name.strip().lower() if name else None
        out = []
        for s in self.sites:
            if layer and layer not in s.layers:
                continue
            if kinds and s.kind not in kinds:
                continue
            if mission_types and s.mission_type not in mission_types:
                continue
            if agency_key and s.agency.lower() != agency_key:
                continue
            if year_from is not None and (s.year is None or s.year < year_from):
                continue
            if year_to is not None and (s.year is None or s.year > year_to):
                continue
            if name_key and name_key not in s.name.lower():
                continue
            if located_only and s.precision == "unknown":
                continue
            out.append(s)
        out.sort(key=lambda s: (s.date_utc or f"{s.year or 9999}-99", s.name))
        return out[: max(1, min(limit, MAX_RESULTS))]

    def agencies(self) -> List[str]:
        return sorted({s.agency for s in self.sites})


@lru_cache(maxsize=1)
def load_catalog(path: Path = CATALOG_PATH) -> LunarCatalog:
    return LunarCatalog(json.loads(path.read_text(encoding="utf-8")))
