"""Small HTTP reporting client used by the nightly build report job."""
import httpx

DEFAULT_TIMEOUT = 5.0


def make_client(proxy_url: str) -> httpx.Client:
    """Build a client that routes traffic through the corporate proxy."""
    return httpx.Client(proxies=proxy_url, timeout=DEFAULT_TIMEOUT)
