"""Build backend/friday/moon/data/lunar_catalog.json from saved copies of its sources.

Nothing in the catalog is typed in by hand except the classification of each row
(which landings failed, which agency flew it). Coordinates, dates and precision come
from the source pages, which are saved first and passed in, so the build is repeatable:

  NSSDCA, "Table of Anthropogenic Impacts and Spacecraft on the Moon" (D. R. Williams)
    https://nssdc.gsfc.nasa.gov/planetary/lunar/lunar_artifact_impacts.html
  USGS/IAU Gazetteer of Planetary Nomenclature, Moon, approved maria and craters
    https://planetarynames.wr.usgs.gov/SearchResults?Target=16_Moon&Feature%20Type=25_Mare,%20maria
    https://planetarynames.wr.usgs.gov/SearchResults?Target=16_Moon&Feature%20Type=9_Crater,%20craters
    https://planetarynames.wr.usgs.gov/Feature/4395  (Oceanus Procellarum)

Usage:
  python scripts/build_lunar_catalog.py --nssdca artifacts.html --maria maria.html \
      --craters craters.html --procellarum procellarum.html --retrieved 2026-11-04
"""

from __future__ import annotations

import argparse
import html
import json
import re
from datetime import datetime
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "backend" / "friday" / "moon" / "data" / "lunar_catalog.json"

NSSDCA_URL = "https://nssdc.gsfc.nasa.gov/planetary/lunar/lunar_artifact_impacts.html"
NSSDCA_ATTRIBUTION = "NASA NSSDCA, Table of Anthropogenic Impacts and Spacecraft on the Moon (D. R. Williams)"
GAZETTEER_ATTRIBUTION = "IAU/USGS Gazetteer of Planetary Nomenclature"

# The table colours rows: green, imaged by LRO; red, location unknown; none, approximate.
GREEN = "#5efe31"
RED = "#ff6363"
# Notes whose text says the coordinates conflict between sources or are unconfirmed.
UNCERTAIN_NOTES = {
    "e": "Sources disagree: other impact sites have been reported for Luna 5.",
    "f": "LROC images show no lander at these coordinates; the site is probably at least 10 km away.",
    "c1": "Sources disagree: the crash site is also given as 12 N, 59 E or 17 N, 49 E.",
    "i": "Contact was lost 2.5 minutes before landing; the site is an estimate.",
    "n": "Unconfirmed: an object in an LROC image at these coordinates may be the lander.",
    "aa": "Placeholder coordinates; the most probable site is crater Regiomontanus.",
}
NOTE_TEXT = {
    "a": "Site typically given as within 29-31 N, 1 W to 1 E.",
    "m": "Estimated from seismic data.",
    "t": "Impacted in Shackleton crater; exact coordinates unknown.",
    "y": "Impacted in permanently shadowed Cabeus crater.",
    "z": "Rover still mobile in January 2023; final position not yet published.",
    "bb": "Object most likely the Chang'e 5-T1 booster; double crater imaged by LROC.",
}

# Landing attempts that ended in a crash. Everything else NSSDCA calls an impact was a
# probe built to hit the Moon or hardware disposed of at the end of its mission.
FAILED_LANDINGS = {
    "Luna 5", "Luna 7", "Luna 8", "Surveyor 2", "Surveyor 4", "Luna 15", "Luna 18",
    "Beresheet", "Vikram", "Hakuto-R Mission 1", "Luna 25", "Hakuto-R Mission 2",
}
IMPACTORS = {"Luna 2", "Ranger 4", "Ranger 6", "Ranger 7", "Ranger 8", "Ranger 9",
             "Chandraya'an 1 MIP", "LCROSS Centaur", "LCROSS spacecraft"}

AGENCIES = [
    (r"^Luna 25", "Roscosmos"), (r"^(Luna|Lunokhod)\b", "USSR"),
    (r"^(Ranger|Surveyor|Lunar Orbiter|Apollo|Explorer|Lunar Prospector|LCROSS|GRAIL|LADEE)", "NASA"),
    (r"^(Hiten|Hagoromo)", "ISAS"), (r"^(Kaguya|Okina|Ouna|SLIM)", "JAXA"),
    (r"^SMART-1", "ESA"), (r"^(Chandraya|Vikram)", "ISRO"),
    (r"^(Chang'e|Yutu|Longjiang)", "CNSA"), (r"^Beresheet", "SpaceIL"),
    (r"^Hakuto-R", "ispace"), (r"^(Odysseus|Intuitive Machines)", "Intuitive Machines"),
    (r"^Blue Ghost", "Firefly Aerospace"),
]

MONTHS = {m: i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July", "August",
     "September", "October", "November", "December"], start=1)}

# Craters smaller than the size cut that matter for exploration or are landmarks.
NOTABLE_CRATERS = {"Tycho", "Copernicus", "Kepler", "Aristarchus", "Plato", "Theophilus",
                   "Shackleton", "Cabeus", "Faustini", "de Gerlache", "Haworth", "Shoemaker"}
CRATER_MIN_KM = 150.0


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _date(text: str) -> tuple[str | None, int | None]:
    m = re.fullmatch(r"(\d{1,2}) (\w+) (\d{4})", text)
    if m and m.group(2) in MONTHS:
        return f"{m.group(3)}-{MONTHS[m.group(2)]:02d}-{int(m.group(1)):02d}", int(m.group(3))
    year = re.search(r"(\d{4})", text)
    return None, int(year.group(1)) if year else None


def _agency(name: str) -> str:
    for pattern, agency in AGENCIES:
        if re.search(pattern, name):
            return agency
    raise ValueError(f"No agency mapping for {name!r}")


def _kind(name: str, landing_type: str) -> str:
    if name in FAILED_LANDINGS:
        return "failed_landing"
    if landing_type == "Crewed Landing":
        return "crewed_landing"
    if landing_type == "Rover":
        return "rover"
    if landing_type in ("Soft Landing", "Lander"):
        return "soft_landing"
    if name in IMPACTORS:
        return "impactor"
    return "disposal_impact"


# What flew, for filtering: hardware left by a mission (rocket stages, ascent stages,
# a jettisoned boom) is a stage; an orbiter is anything sent to circle the Moon.
STAGE = re.compile(r"S-IVB|booster|Booster|ascent stage|Ascent Craft|MS boom|Apollo 10 LM descent stage")
ORBITER = re.compile(
    r"^(Luna (10|11|12|14|19|22)|Lunar Orbiter|Explorer|Hiten|Hagoromo|Lunar Prospector|SMART-1|Okina|Ouna"
    r"|Chang'e 1$|Kaguya|GRAIL|LADEE|Longjiang|Apollo 1[56] subsatellite)"
)


def _mission_type(name: str, kind: str) -> str:
    if kind in ("soft_landing", "crewed_landing", "rover", "failed_landing"):
        return "lander"
    if STAGE.search(name):
        return "stage"
    if ORBITER.search(name):
        return "orbiter"
    if kind == "impactor":
        return "impactor"
    raise ValueError(f"No mission type for {name!r}")


def nssdca_sites(path: Path, retrieved: str) -> list[dict]:
    page = path.read_text(encoding="latin-1")
    sites = []
    for row in re.findall(r"<tr([^>]*)>(.*?)</tr>", page, re.S | re.I):
        attrs, body = row
        cells = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", body, re.S | re.I)
        if len(cells) < 6 or _text(cells[0]) == "Spacecraft":
            continue
        name = _text(cells[0])
        landing_type = _text(cells[1])
        date, year = _date(_text(cells[2]))
        coords = _text(cells[4])
        note = _text(cells[5])
        colour = (re.search(r'bgcolor="([^"]+)"', attrs) or [None, ""])[1].lower()
        mission_url = (re.search(r'href="([^"]+display\.action[^"]+)"', cells[0]) or [None, None])[1]
        lroc_url = (re.search(r'href="(https?://(?:www\.)?lroc[^"]+)"', cells[3]) or [None, None])[1]

        latitude = longitude = None
        m = re.fullmatch(r"(-?[\d.]+), (-?[\d.]+)", coords)
        if m and colour != RED:
            latitude = float(m.group(1))
            longitude = float(m.group(2))
            if longitude > 180:
                longitude -= 360
        if latitude is None:
            precision = "unknown"
        elif note in UNCERTAIN_NOTES:
            precision = "uncertain"
        elif colour == GREEN:
            precision = "confirmed"
        else:
            precision = "approximate"

        decimals = max((len(p.split(".")[1]) if "." in p else 0) for p in coords.split(", ")) if m else 0
        if latitude is not None:
            latitude, longitude = round(latitude, max(decimals, 1)), round(longitude, max(decimals, 1))
        kind = _kind(name, landing_type)
        sites.append({
            "id": f"nssdca:{_slug(name)}",
            "name": name,
            "kind": kind,
            # A crashed landing attempt is also an impact site, so it belongs to both layers.
            "layers": ["impacts"] if kind in ("impactor", "disposal_impact")
            else ["landings", "impacts"] if kind == "failed_landing" else ["landings"],
            "mission_type": _mission_type(name, kind),
            "agency": _agency(name),
            "date_utc": date,
            "year": year,
            "latitude": latitude,
            "longitude": longitude,
            "precision": precision,
            # NSSDCA: "Precision of knowledge of location is reflected in the precision of the
            # coordinates"; 0.001 degree is about 30 m on the Moon.
            "coordinate_decimals": decimals if latitude is not None else None,
            "note": UNCERTAIN_NOTES.get(note) or NOTE_TEXT.get(note),
            "source": "NSSDCA",
            "source_url": NSSDCA_URL,
            "mission_url": mission_url.replace("http://", "https://") if mission_url else None,
            "imagery_url": lroc_url.replace("http://", "https://") if lroc_url else None,
            "attribution": NSSDCA_ATTRIBUTION,
            "reference_frame": "Mean Earth/Polar Axis, DE421",
            "retrieved_at": retrieved,
        })
    return sites


def _gazetteer_rows(path: Path) -> list[list[str]]:
    page = path.read_text(encoding="utf-8", errors="replace")
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S | re.I):
        cells = [_text(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S | re.I)]
        if len(cells) >= 19 and cells[0].isdigit() and cells[17] == "Approved":
            out.append(cells)
    return out


def _feature(feature_id: str, name: str, kind: str, diameter: float, lat: float, lon: float, retrieved: str) -> dict:
    return {
        "id": f"iau:{feature_id}",
        "name": name,
        "kind": kind,
        "latitude": lat,
        "longitude": lon,
        "diameter_km": round(diameter, 1),
        "source": "IAU/USGS Gazetteer",
        "source_url": f"https://planetarynames.wr.usgs.gov/Feature/{feature_id}",
        "attribution": GAZETTEER_ATTRIBUTION,
        "retrieved_at": retrieved,
    }


def gazetteer_features(maria: Path, craters: Path, procellarum: Path, retrieved: str) -> list[dict]:
    features = [_feature(c[0], c[1], "mare", float(c[4]), float(c[5]), float(c[6]), retrieved)
                for c in _gazetteer_rows(maria)]
    for c in _gazetteer_rows(craters):
        if float(c[4]) >= CRATER_MIN_KM or c[1] in NOTABLE_CRATERS:
            features.append(_feature(c[0], c[1], "crater", float(c[4]), float(c[5]), float(c[6]), retrieved))
    page = _text(procellarum.read_text(encoding="utf-8", errors="replace"))
    num = r"(-?[\d.]+)"
    lat = re.search(r"Center Latitude " + num, page)
    lon = re.search(r"Center Longitude " + num, page)
    dia = re.search(r"Diameter " + num + " km", page)
    if not (lat and lon and dia and "Oceanus Procellarum" in page):
        raise ValueError("The Oceanus Procellarum page did not have the expected fields")
    features.append(_feature("4395", "Oceanus Procellarum", "oceanus", float(dia.group(1)),
                             float(lat.group(1)), float(lon.group(1)), retrieved))
    return sorted(features, key=lambda f: (f["kind"], f["name"]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--nssdca", type=Path, required=True)
    parser.add_argument("--maria", type=Path, required=True)
    parser.add_argument("--craters", type=Path, required=True)
    parser.add_argument("--procellarum", type=Path, required=True)
    parser.add_argument("--retrieved", required=True, help="Date the pages were saved, YYYY-MM-DD")
    args = parser.parse_args()
    datetime.strptime(args.retrieved, "%Y-%m-%d")

    sites = nssdca_sites(args.nssdca, args.retrieved)
    features = gazetteer_features(args.maria, args.craters, args.procellarum, args.retrieved)
    updated = re.search(r"Last Updated:\s*([^<,]+)", args.nssdca.read_text(encoding="latin-1"))
    catalog = {
        "retrieved_at": args.retrieved,
        "sources": [
            {"name": "NSSDCA", "url": NSSDCA_URL, "attribution": NSSDCA_ATTRIBUTION,
             "source_updated": updated.group(1).strip() if updated else None},
            {"name": "IAU/USGS Gazetteer", "url": "https://planetarynames.wr.usgs.gov/",
             "attribution": GAZETTEER_ATTRIBUTION},
        ],
        "sites": sites,
        "features": features,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(catalog, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    counts = {p: sum(1 for s in sites if s["precision"] == p) for p in ("confirmed", "approximate", "uncertain", "unknown")}
    print(f"{len(sites)} sites {counts}, {len(features)} features -> {OUT}")


if __name__ == "__main__":
    main()
