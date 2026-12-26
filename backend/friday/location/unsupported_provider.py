"""Stands in where the app has no way to read the device's position."""

import os

from schemas.contracts import DeviceLocationFix, FixStatus
from backend.friday.location.base import BaseLocationProvider
from backend.friday.location.windows_provider import WindowsLocationProvider

REASON = "Reading this computer's location is only supported on Windows for now"


class UnsupportedLocationProvider(BaseLocationProvider):
    async def get_current_location(self) -> DeviceLocationFix:
        return DeviceLocationFix(status=FixStatus.UNAVAILABLE, provider="none", details=REASON)

    async def check_provider_status(self) -> str:
        return "unsupported"


def default_location_provider() -> BaseLocationProvider:
    return WindowsLocationProvider() if os.name == "nt" else UnsupportedLocationProvider()
