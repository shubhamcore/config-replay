"""Retry policy used by the fetch queue."""
import urllib3


def retry_methods() -> list[str]:
    print(f"[retry-policy] urllib3=={urllib3.__version__} loaded from {urllib3.__file__}")
    return sorted(urllib3.util.Retry.DEFAULT_METHOD_WHITELIST)
