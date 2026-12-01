"""Pick the reporting date for a UTC timestamp."""
import os
from datetime import datetime, timezone


def reporting_date(ts: int) -> str:
    local = datetime.fromtimestamp(ts, tz=timezone.utc).astimezone()
    print(f"[daily-report] TZ={os.environ.get('TZ', '')} local={local.isoformat()}")
    return local.date().isoformat()
