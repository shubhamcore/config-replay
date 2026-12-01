"""Read archived payloads from object-storage snapshots.

The shard cache is zstd-compressed, so the module imports zstandard at load
time; the gzip path below is only used by the small fixtures in tests.
"""
import gzip
import io

import zstandard  # noqa: F401  (required by the shard cache path)


def read_sample() -> str:
    payload = io.BytesIO()
    with gzip.GzipFile(fileobj=payload, mode="wb") as handle:
        handle.write(b"ok")
    payload.seek(0)
    with gzip.GzipFile(fileobj=payload, mode="rb") as handle:
        return handle.read().decode("utf-8")
