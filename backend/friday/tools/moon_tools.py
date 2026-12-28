"""Tools that let the assistant answer about the Moon and move the Moon view."""

from typing import Any, Dict, Optional, Tuple

from schemas.contracts import PermissionType
from backend.friday.earth.actions import validate_action
from backend.friday.moon.catalog import load_catalog
from backend.friday.moon.horizons import ATTRIBUTION as HORIZONS_ATTRIBUTION, HorizonsProvider, horizons_provider
from backend.friday.moon.records import site_summary
from backend.friday.tools.base import BaseTool

MOON_PRESETS = [
    "global_moon", "near_side", "far_side", "north_pole", "south_pole",
    "apollo_region", "lunar_south_pole", "spacecraft_tracking", "impact_sites",
]
SITE_KINDS = ["soft_landing", "crewed_landing", "rover", "failed_landing", "impactor", "disposal_impact"]


class GetLunarSitesTool(BaseTool):
    """Published lunar landing and impact sites from the local NSSDCA-derived catalog."""

    name = "get_lunar_sites"
    description = (
        "Look up where spacecraft landed on or struck the Moon, from NASA NSSDCA's table of lunar sites "
        "(local catalog, no network). Filter by layer (landings or impacts), kind, agency (e.g. NASA, USSR, "
        "CNSA, ISRO, JAXA), mission type, year range, or name. Each site has a precision: confirmed (seen in "
        "LRO images), approximate, uncertain, or unknown (no published location). Report precision as given; "
        "never supply coordinates the result does not contain. Requires world:read."
    )
    required_permission = PermissionType.WORLD_READ
    parameters_schema = {
        "type": "object",
        "properties": {
            "layer": {"type": "string", "enum": ["landings", "impacts"]},
            "kind": {"type": "string", "enum": SITE_KINDS},
            "agency": {"type": "string"},
            "mission_type": {"type": "string", "enum": ["lander", "impactor", "orbiter", "stage"]},
            "year_from": {"type": "integer", "minimum": 1959, "maximum": 2100},
            "year_to": {"type": "integer", "minimum": 1959, "maximum": 2100},
            "name": {"type": "string", "description": "Part of a mission name, such as Apollo 11 or Chang'e"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100, "description": "Defaults to 50"},
        },
        "additionalProperties": False,
    }

    async def execute(self, arguments: Dict[str, Any]) -> Dict[str, Any]:
        year_from, year_to = arguments.get("year_from"), arguments.get("year_to")
        if year_from is not None and year_to is not None and year_to < year_from:
            raise ValueError("year_to is before year_from")
        catalog = load_catalog()
        sites = catalog.query(
            layer=arguments.get("layer"),
            kinds=[arguments["kind"]] if arguments.get("kind") else None,
            mission_types=[arguments["mission_type"]] if arguments.get("mission_type") else None,
            agency=arguments.get("agency"),
            year_from=year_from,
            year_to=year_to,
            name=arguments.get("name"),
            limit=min(int(arguments.get("limit", 50)), 100),
        )
        return {
            "ok": True,
            "count": len(sites),
            "sites": [site_summary(s) for s in sites],
            "provider": "NSSDCA",
            "attribution": catalog.sources[0]["attribution"],
            "retrieved_at": catalog.retrieved_at,
            "note": "Sites with precision 'unknown' have no published location and are not drawn.",
        }

    async def verify(self, arguments: Dict[str, Any], raw_output: Any) -> Tuple[bool, Optional[str]]:
        if not isinstance(raw_output, dict) or not raw_output.get("ok"):
            return False, "Lunar site lookup failed"
        return True, f"Verified {raw_output.get('count', 0)} lunar sites from the NSSDCA catalog"


class GetLunarSpacecraftTool(BaseTool):
    """Where lunar orbiters are now, from JPL Horizons ephemerides."""

    name = "get_lunar_spacecraft"
    description = (
        "List lunar spacecraft with their status and, where JPL Horizons has a current ephemeris, the point "
        "on the Moon below each one and its altitude now. A spacecraft without a current ephemeris has no "
        "position; say so rather than estimating one. Requires world:read."
    )
    required_permission = PermissionType.WORLD_READ
    parameters_schema = {"type": "object", "properties": {}, "additionalProperties": False}

    def __init__(self, provider: Optional[HorizonsProvider] = None) -> None:
        self.provider = provider or horizons_provider

    async def execute(self, arguments: Dict[str, Any]) -> Dict[str, Any]:
        crafts = await self.provider.track()
        return {
            "ok": True,
            "spacecraft": [
                {
                    "id": c.id, "name": c.name, "agency": c.agency, "status": c.status,
                    "status_basis": c.status_basis, "tracking": c.tracking,
                    "tracking_details": c.tracking_details,
                    "now": c.current.model_dump() if c.current else None,
                }
                for c in crafts
            ],
            "tracked": sum(1 for c in crafts if c.tracking == "live"),
            "provider": "JPL Horizons",
            "attribution": HORIZONS_ATTRIBUTION,
        }

    async def verify(self, arguments: Dict[str, Any], raw_output: Any) -> Tuple[bool, Optional[str]]:
        if not isinstance(raw_output, dict) or not raw_output.get("ok"):
            return False, "Lunar spacecraft lookup failed"
        return True, f"{raw_output.get('tracked', 0)} lunar spacecraft have a current JPL Horizons ephemeris"


class ControlMoonTool(BaseTool):
    """Request a change to the Moon view. Requests are validated and applied by the Earth screen."""

    name = "control_moon"
    description = (
        "Change what the Moon view shows. show_moon / show_earth switch between the Moon and the Earth; "
        "moon_preset moves the camera (global_moon, near_side, far_side, north_pole, south_pole, "
        "apollo_region, lunar_south_pole, spacecraft_tracking, impact_sites); moon_focus flies to a lunar "
        "latitude and longitude; moon_layer turns landings, impacts, spacecraft or features on or off; "
        "select_moon selects a site, feature or spacecraft by the id a lunar tool returned. The Earth screen "
        "confirms each request; until it does, say you asked it to show something, not that it is shown."
    )
    required_permission = PermissionType.EARTH_VIEW
    parameters_schema = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["show_moon", "show_earth", "moon_preset", "moon_focus", "moon_layer", "select_moon"],
            },
            "preset": {"type": "string", "enum": MOON_PRESETS},
            "latitude": {"type": "number", "minimum": -90, "maximum": 90},
            "longitude": {"type": "number", "minimum": -180, "maximum": 180},
            "range": {"type": "string", "enum": ["global", "regional", "local"]},
            "layer": {"type": "string", "enum": ["landings", "impacts", "spacecraft", "features"]},
            "enabled": {"type": "boolean"},
            "id": {"type": "string", "description": "A site, feature or spacecraft id, such as nssdca:luna-9 or lro"},
            "label": {"type": "string"},
        },
        "required": ["action"],
        "additionalProperties": False,
    }

    @staticmethod
    def build_action(arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Turn tool arguments into one validated action. Raises ValueError if they don't make one."""
        kind = arguments.get("action")
        fields = {k: v for k, v in arguments.items() if k != "action" and v is not None}
        if kind in ("show_moon", "show_earth"):
            return validate_action({"type": "set_body", "body": "moon" if kind == "show_moon" else "earth"})
        allowed = {
            "moon_preset": {"preset"},
            "moon_focus": {"latitude", "longitude", "range", "label"},
            "moon_layer": {"layer", "enabled"},
            "select_moon": {"id"},
        }.get(kind)
        if allowed is None:
            raise ValueError(f"Unknown Moon action: {kind!r}")
        return validate_action({"type": kind, **{k: v for k, v in fields.items() if k in allowed}})

    async def execute(self, arguments: Dict[str, Any]) -> Dict[str, Any]:
        action = self.build_action(arguments)
        # Anything on the Moon needs the Moon on screen first.
        actions = [action] if action["type"] == "set_body" else [{"type": "set_body", "body": "moon"}, action]
        return {
            "ok": True,
            "requested": action,
            "requested_actions": actions,
            "note": "Sent to the Earth screen. It reports whether it applied this; it is not confirmed yet.",
        }

    async def verify(self, arguments: Dict[str, Any], raw_output: Any) -> Tuple[bool, Optional[str]]:
        return False, "Requested; the Earth screen confirms whether it applied it"
