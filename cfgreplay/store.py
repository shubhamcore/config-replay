"""JSON-file persistence for captured runs, diagnoses and verifications.

Layout (all under ``data/`` by default, override with ``CFG_DATA_DIR``):

    data/cases/<case_id>/session.json   # the whole session for one case
    data/runs/<run_id>.json             # one captured run (snapshot + log)

Sessions are small; keeping them as plain JSON makes the benchmark, the UI and
the tests read exactly the same data.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_LOCK = threading.RLock()


def data_root() -> Path:
    return Path(os.environ.get("CFG_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def new_run_id(kind: str) -> str:
    return f"{kind}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:6]}"


class Store:
    def __init__(self, root: Path | None = None):
        self.root = Path(root) if root else data_root()
        (self.root / "cases").mkdir(parents=True, exist_ok=True)
        (self.root / "runs").mkdir(parents=True, exist_ok=True)

    # -- session ------------------------------------------------------------
    def _session_path(self, case_id: str) -> Path:
        return self.root / "cases" / case_id / "session.json"

    def load_session(self, case_id: str) -> dict[str, Any] | None:
        path = self._session_path(case_id)
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None

    def save_session(self, session: dict[str, Any]) -> None:
        with _LOCK:
            path = self._session_path(session["case_id"])
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(session, indent=2), encoding="utf-8")
            os.replace(tmp, path)

    def delete_session(self, case_id: str) -> None:
        with _LOCK:
            path = self._session_path(case_id)
            if path.is_file():
                path.unlink()

    def list_sessions(self) -> list[str]:
        return sorted(p.parent.name for p in (self.root / "cases").glob("*/session.json"))

    # -- individual runs ----------------------------------------------------
    def save_run(self, run: dict[str, Any]) -> None:
        with _LOCK:
            path = self.root / "runs" / f"{run['run_id']}.json"
            path.write_text(json.dumps(run, indent=2), encoding="utf-8")

    def load_run(self, run_id: str) -> dict[str, Any] | None:
        path = self.root / "runs" / f"{run_id}.json"
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
