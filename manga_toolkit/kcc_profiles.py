"""Device profiles supported by the KCC engine.

Profiles and labels mirror the KCC v13.0.4 profile list while keeping the
Kobo, reMarkable and OTHER profiles that the original kcc-cloud integration
accepted.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional


@dataclass(frozen=True)
class DeviceProfile:
    """A selectable KCC device profile."""

    id: str
    label: str
    family: str


def _profile(profile_id: str, label: str, family: str) -> DeviceProfile:
    return DeviceProfile(id=profile_id, label=label, family=family)


# Kindle profiles available in KCC v13.0.4 (ProfilesKindlePDOC).
_KINDLE_PROFILES = [
    _profile("K1", "Kindle 1", "kindle"),
    _profile("K2", "Kindle 2", "kindle"),
    _profile("KDX", "Kindle DX/DXG", "kindle"),
    _profile("K34", "Kindle Keyboard/Touch", "kindle"),
    _profile("K57", "Kindle 5/7", "kindle"),
    _profile("KPW", "Kindle Paperwhite 1/2", "kindle"),
    _profile("KV", "Kindle Voyage", "kindle"),
    _profile("KPW34", "Kindle Paperwhite 3/4/Oasis", "kindle"),
    _profile("K810", "Kindle 8/10", "kindle"),
    _profile("KO", "Kindle Oasis 2/3", "kindle"),
    _profile("K11", "Kindle 11/2026", "kindle"),
    _profile("KPW5", "Kindle Paperwhite 5/Signature Edition", "kindle"),
    _profile("KPW6", "Kindle Paperwhite 6/2026", "kindle"),
    _profile("K1920", "Kindle 1440x1920", "kindle"),
    _profile("KS1860", "Kindle 1860", "kindle"),
    _profile("KS1920", "Kindle 1920", "kindle"),
    _profile("KS1240", "Kindle 1240", "kindle"),
    _profile("KS1324", "Kindle 1324", "kindle"),
    _profile("KS", "Kindle Scribe 1/2", "kindle"),
    _profile("KCS", "Kindle Colorsoft", "kindle"),
    _profile("KS3", "Kindle Scribe 3", "kindle"),
    _profile("KSCS", "Kindle Scribe Colorsoft", "kindle"),
]

# Kobo profiles from the kcc-cloud enum (labels updated to KCC v13.0.4).
_KOBO_PROFILES = [
    _profile("KoMT", "Kobo Mini/Touch", "kobo"),
    _profile("KoG", "Kobo Glo", "kobo"),
    _profile("KoGHD", "Kobo Glo HD", "kobo"),
    _profile("KoA", "Kobo Aura", "kobo"),
    _profile("KoAHD", "Kobo Aura HD", "kobo"),
    _profile("KoAH2O", "Kobo Aura H2O", "kobo"),
    _profile("KoAO", "Kobo Aura ONE", "kobo"),
    _profile("KoN", "Kobo Nia", "kobo"),
    _profile("KoC", "Kobo Clara HD/Kobo Clara 2E/Kobo Clara BW", "kobo"),
    _profile("KoCC", "Kobo Clara Colour", "kobo"),
    _profile("KoL", "Kobo Libra H2O/Kobo Libra 2", "kobo"),
    _profile("KoLC", "Kobo Libra Colour", "kobo"),
    _profile("KoF", "Kobo Forma", "kobo"),
    _profile("KoS", "Kobo Sage", "kobo"),
    _profile("KoE", "Kobo Elipsa", "kobo"),
]

# reMarkable profiles (including Paper Pro Move from KCC v13.0.4).
_REMARKABLE_PROFILES = [
    _profile("Rmk1", "reMarkable 1", "remarkable"),
    _profile("Rmk2", "reMarkable 2", "remarkable"),
    _profile("RmkPP", "reMarkable Paper Pro", "remarkable"),
    _profile("RmkPPMove", "reMarkable Paper Pro Move", "remarkable"),
]

# Fixed-resolution profiles supported by KCC v13.0.4.
_FIXED_RESOLUTIONS = [
    (1072, 1448),
    (1264, 1680),
    (1404, 1872),
    (1536, 2048),
    (1650, 2200),
    (1860, 2480),
    (2400, 3200),
]
_FIXED_PROFILES = [
    _profile(f"{width}x{height}", f"{width}x{height}", "fixed")
    for width, height in _FIXED_RESOLUTIONS
]

_OTHER_PROFILES = [
    _profile("OTHER", "Other", "other"),
]

PROFILES = (
    _KINDLE_PROFILES
    + _KOBO_PROFILES
    + _REMARKABLE_PROFILES
    + _FIXED_PROFILES
    + _OTHER_PROFILES
)

DEVICE_PROFILES: Dict[str, DeviceProfile] = {
    profile.id: profile for profile in PROFILES
}
PROFILE_LABELS: Dict[str, str] = {
    profile.id: profile.label for profile in PROFILES
}

DEFAULT_PROFILE = "KV"
COLOR_PROFILE_IDS = {"KCS", "KSCS", "KoCC", "KoLC"}


def validate_profile(profile_id: str) -> str:
    """Return the canonical profile id or raise ``ValueError``."""
    value = (profile_id or "").strip()
    if value in DEVICE_PROFILES:
        return value
    # Profile ids in KCC are case-sensitive, but accept a case-insensitive
    # match for user convenience and normalize to the canonical id.
    lowered = {key.lower(): key for key in DEVICE_PROFILES}
    if value.lower() in lowered:
        return lowered[value.lower()]
    valid = ", ".join(DEVICE_PROFILES)
    raise ValueError(f"unknown profile '{profile_id}'. Valid profiles: {valid}")


def get_profile(profile_id: str) -> Optional[DeviceProfile]:
    """Return the profile definition for ``profile_id`` (or ``None``)."""
    try:
        canonical = validate_profile(profile_id)
    except ValueError:
        return None
    return DEVICE_PROFILES[canonical]


def profile_label(profile_id: str) -> str:
    """Return a human readable label for a profile id."""
    try:
        canonical = validate_profile(profile_id)
    except ValueError:
        return profile_id
    return DEVICE_PROFILES[canonical].label
