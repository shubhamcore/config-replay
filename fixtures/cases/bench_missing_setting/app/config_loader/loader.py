"""Load the tenant API base URL from the environment."""
import os


def api_base() -> str:
    value = os.environ.get("APP_API_BASE")
    if not value:
        raise RuntimeError("APP_API_BASE is not configured")
    return value
