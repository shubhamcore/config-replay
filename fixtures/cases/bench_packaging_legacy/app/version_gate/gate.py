"""Release gate that accepted legacy (non-PEP440) version strings."""
from packaging.version import LegacyVersion


def is_legacy_version(text: str) -> bool:
    return isinstance(LegacyVersion(text), LegacyVersion)
