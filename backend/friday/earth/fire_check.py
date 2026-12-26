"""Finds fire facts in an answer that no tool returned.

A small local model can write a convincing number that no source gave it. This check is
deterministic and covers only what can be compared exactly: fire strengths in megawatts,
detection counts, and coordinates. Place names can't be checked, because FIRMS has none.
When a phrase could be honest, it is let through: a warning that cries wolf is ignored.
"""

import re
from typing import Any, Dict, Iterator, List, Tuple

_NUMBER = r"(?<![\d.,])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_POWER = re.compile(_NUMBER + r"\s*(?:MW\b|megawatts?\b)", re.I)
_COUNT = re.compile(
    _NUMBER + r"\s+(?:(?:active|satellite|fire|heat|thermal|strong|strongest|recent|separate|nearby|new|total|more|other)\s+){0,3}"
    r"(detections?|hotspots?|fires?|wildfires?)\b", re.I)
# "-17.14, 133.06", "17.14°S, 133.06°E", "latitude: -17.14, longitude: 133.06"
_COORDS = re.compile(
    r"(\(|\bat\s|\bnear\s|\blat(?:itude)?\b:?\s*(?:of\s)?|\bcoordinates\b:?\s*)?"
    r"(?<![\d.])(-?\d{1,2}\.\d+)\s*(°?)\s*([NS]\b)?\s*(?:,|/|and\b)?\s*(?:lon(?:g|gitude)?\b:?\s*(?:of\s)?)?"
    r"(-?\d{1,3}\.\d+)(?![\d.])\s*°?\s*([EW]\b)?(?!\s*(?:MW|megawatt|km|%))", re.I)
# Limits and ranges describe a filter, not a record: "over 100 MW", "between 5 and 40 MW".
_LIMIT = re.compile(
    r"(?:over|above|under|below|exceed(?:s|ing)?|than|least|most|up to|between|from|to|and|threshold(?: of)?|[<>≥≤\-–])\s*$", re.I)
_ROUGH = re.compile(r"(?:about|around|roughly|approximately|approx\.?|nearly|almost|some|~|≈)\s*$", re.I)


def _value(text: str) -> float:
    return float(text.replace(",", ""))


def _precision(text: str, rough: bool) -> float:
    """How far the real value may be from the one written: one unit of its last meaningful digit."""
    digits = text.replace(",", "")
    if "." in digits:
        return 10.0 ** -len(digits.split(".")[1])
    zeros = len(digits) - len(digits.rstrip("0")) if rough else 0
    return 10.0 ** zeros


def _positions(data: Any) -> Iterator[Tuple[float, float]]:
    """Every latitude and longitude pair anywhere in a tool's arguments or output."""
    if isinstance(data, dict):
        lat, lng = data.get("latitude"), data.get("longitude")
        if isinstance(lat, (int, float)) and isinstance(lng, (int, float)):
            yield lat, lng
        for value in data.values():
            yield from _positions(value)
    elif isinstance(data, (list, tuple)):
        for value in data:
            yield from _positions(value)


def unmatched_fire_claims(answer: str, question: str, results: List[Tuple[str, Dict[str, Any], Any]]) -> List[str]:
    """Strengths, counts and positions in ``answer`` that no tool returned this turn.

    ``results`` holds each tool call's name, arguments and output. Nothing is checked unless
    active fires were looked up. A lookup that failed or found nothing supports no fires at all.
    """
    lookups = [out for name, _, out in results if name == "get_active_fires" and isinstance(out, dict)]
    if not lookups:
        return []
    text = answer.replace("*", "").replace("`", "").replace("\u2212", "-")
    strengths = [f["frp_mw"] for out in lookups for f in out.get("fires", []) if f.get("frp_mw") is not None]
    asked = {_value(n) for n in re.findall(_NUMBER, question)}
    most = sum(out.get("total_detections", 0) for out in lookups)
    others = any(name in ("get_natural_events", "get_disaster_alerts") for name, _, _ in results)
    known = [p for _, arguments, out in results for p in (*_positions(arguments), *_positions(out))]
    found: List[Tuple[int, str]] = []

    for m in _POWER.finditer(text):
        before = text[: m.start()]
        value, slack = _value(m[1]), _precision(m[1], bool(_ROUGH.search(before)))
        if not (value in asked or _LIMIT.search(before) or any(abs(value - s) <= slack for s in strengths)):
            found.append((m.start(), m[0]))

    for m in _COUNT.finditer(text):
        before = text[: m.start()]
        value, noun = _value(m[1]), m[2].lower()
        named_fires = noun.startswith(("fire", "wildfire"))
        year = named_fires and "," not in m[1] and 1900 <= value <= 2100
        # A smaller count can be an honest subset; more than were found can't be.
        slack = _precision(m[1], True) if _ROUGH.search(before) else 0
        if value - slack > most or (slack == 0 and value > most):
            if not (value in asked or year or (named_fires and others) or _LIMIT.search(before)):
                found.append((m.start(), m[0]))

    for m in _COORDS.finditer(text):
        cue, lat_text, degree, ns, lng_text, ew = m.groups()
        if not (cue or degree or ns or ew):
            continue
        lat, lng = float(lat_text), float(lng_text)
        if abs(lat) > 90 or abs(lng) > 180:
            continue
        lat = -abs(lat) if (ns or "").upper() == "S" else lat
        lng = -abs(lng) if (ew or "").upper() == "W" else lng
        if not any(abs(lat - a) <= _precision(lat_text.lstrip("-"), False) and abs(lng - b) <= _precision(lng_text.lstrip("-"), False)
                   for a, b in known):
            found.append((m.start(2), text[m.start(2): m.end()].strip()))

    return list(dict.fromkeys(claim for _, claim in sorted(found)))
