"""Text normalisation for the ingest pipeline."""


def parse_label(raw: str | None) -> str:
    return (raw or "").strip()
