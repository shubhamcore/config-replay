"""Compare loose version strings for the artifact index."""
from distutils.version import LooseVersion


def older_than(a: str, b: str) -> bool:
    return LooseVersion(a) < LooseVersion(b)
