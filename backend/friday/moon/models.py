"""Typed lunar records. Every record says where it came from, when, and how well it is known.

Historical records (where a spacecraft landed or struck) and live tracking (where an
orbiter is now) are different things and are kept in different types: a site is a
fixed, published coordinate; an observation is a sample from a current ephemeris.
"""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

# How well a location is known, as the source states it.
#   confirmed   - the hardware or its crater is seen in LROC images
#   approximate - a published estimate (tracking, seismic data, mission reports)
#   uncertain   - sources disagree, or the published site is known to be wrong
#   unknown     - no published location; never drawn on the Moon
Precision = Literal["confirmed", "approximate", "uncertain", "unknown"]
Confidence = Literal["high", "medium", "low"]
SiteKind = Literal["soft_landing", "crewed_landing", "rover", "failed_landing", "impactor", "disposal_impact"]
SiteLayer = Literal["landings", "impacts"]
MissionType = Literal["lander", "impactor", "orbiter", "stage"]
FeatureKind = Literal["mare", "oceanus", "crater"]
SpacecraftStatus = Literal["operational", "in_transit", "decommissioned", "historical", "unknown"]
TrackingState = Literal["live", "no_current_ephemeris", "unavailable"]

CONFIDENCE_FOR_PRECISION = {"confirmed": "high", "approximate": "medium", "uncertain": "low", "unknown": "low"}
LANDING_KINDS = {"soft_landing", "crewed_landing", "rover", "failed_landing"}
IMPACT_KINDS = {"impactor", "disposal_impact", "failed_landing"}


class Provenance(BaseModel):
    """Where a record came from. Required on every lunar record."""

    model_config = {"extra": "forbid"}

    source: str = Field(..., min_length=1, max_length=80)
    source_url: Optional[str] = Field(default=None, max_length=500, pattern="^https://")
    attribution: str = Field(..., min_length=1, max_length=200)
    retrieved_at: str = Field(..., min_length=10, max_length=40)


class LunarFeature(Provenance):
    """A named surface feature, at its IAU-gazetteer centre."""

    id: str = Field(..., max_length=40)
    name: str = Field(..., max_length=80)
    kind: FeatureKind
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    diameter_km: float = Field(..., ge=0, le=5000)
    confidence: Confidence = "high"


class LunarSite(Provenance):
    """Where a spacecraft or its hardware came down, from a published table."""

    id: str = Field(..., max_length=80)
    name: str = Field(..., max_length=80)
    kind: SiteKind
    layers: List[SiteLayer] = Field(..., min_length=1, max_length=2)
    mission_type: MissionType
    agency: str = Field(..., max_length=40)
    date_utc: Optional[str] = Field(default=None, max_length=10)
    year: Optional[int] = Field(default=None, ge=1959, le=2100)
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    precision: Precision
    coordinate_decimals: Optional[int] = Field(default=None, ge=0, le=6)
    note: Optional[str] = Field(default=None, max_length=300)
    mission_url: Optional[str] = Field(default=None, max_length=500, pattern="^https://")
    imagery_url: Optional[str] = Field(default=None, max_length=500, pattern="^https://")
    reference_frame: str = Field(..., max_length=60)

    @model_validator(mode="after")
    def _location_matches_precision(self) -> "LunarSite":
        located = self.latitude is not None and self.longitude is not None
        if located == (self.precision == "unknown"):
            raise ValueError(f"{self.id}: a site has coordinates exactly when its precision is not 'unknown'")
        return self

    @property
    def confidence(self) -> Confidence:
        return CONFIDENCE_FOR_PRECISION[self.precision]


class LunarLandingSite(LunarSite):
    """A landing, including attempts that crashed. Planned sites are not in the catalog yet."""

    @model_validator(mode="after")
    def _is_landing(self) -> "LunarLandingSite":
        if self.kind not in LANDING_KINDS:
            raise ValueError(f"{self.id} is not a landing")
        return self


class LunarImpactSite(LunarSite):
    """An impact: an impactor probe, disposed hardware, or a landing attempt that crashed."""

    @model_validator(mode="after")
    def _is_impact(self) -> "LunarImpactSite":
        if self.kind not in IMPACT_KINDS:
            raise ValueError(f"{self.id} is not an impact")
        return self


class LunarObservation(BaseModel):
    """One ephemeris sample: the point under the spacecraft, in Moon body-fixed coordinates."""

    model_config = {"extra": "forbid"}

    time_utc: str = Field(..., max_length=25)
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    altitude_km: float = Field(..., ge=-10, le=500000)


class LunarOrbit(Provenance):
    """A window of ephemeris samples around now. Positions between samples are interpolated."""

    spacecraft_id: str = Field(..., max_length=40)
    step_seconds: int = Field(..., ge=10, le=3600)
    frame: str = "Moon body-fixed (IAU), east longitude, altitude above the 1737.4 km sphere"
    samples: List[LunarObservation] = Field(..., max_length=240)


class LunarMission(BaseModel):
    """A spacecraft mission to the Moon that a source documents."""

    model_config = {"extra": "forbid"}

    id: str = Field(..., max_length=40)
    name: str = Field(..., max_length=80)
    agency: str = Field(..., max_length=40)
    mission_type: MissionType
    launched: Optional[str] = Field(default=None, max_length=10)
    status: SpacecraftStatus
    status_basis: str = Field(..., max_length=300)
    mission_url: Optional[str] = Field(default=None, max_length=500, pattern="^https://")


class LunarSpacecraft(LunarMission):
    """A mission with a JPL Horizons ephemeris, and what tracking it found right now."""

    horizons_id: int
    tracking: TrackingState = "unavailable"
    tracking_details: Optional[str] = Field(default=None, max_length=300)
    current: Optional[LunarObservation] = None
    orbit: Optional[LunarOrbit] = None
