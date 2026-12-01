"""Config Replay web server (stdlib only).

    python -m cfgreplay.server            # http://127.0.0.1:8777  (local by default)

Routes
------
GET  /                              static UI
GET  /api/health                    runner + AI status
GET  /api/cases                     bundled fixture cases
GET  /api/cases/<id>                session view (runs, diff, diagnosis, verifications)
POST /api/cases/<id>/capture        capture baseline + failing with real Docker runs
POST /api/cases/<id>/diagnose       {"mode": "auto"|"heuristic"|"ai"}
POST /api/cases/<id>/verify         {"change_id": "..."}  apply one supported change and rerun
POST /api/cases/<id>/rerun-failing  rerun the failing env unchanged (honesty check)
POST /api/import                    imported snapshots + log -> diagnosis-only session
POST /api/reset/<id>                forget a captured session

The server only ever executes fixture-defined commands. Snapshots and logs
arriving from the browser are treated as data and validated against the schema.
"""

from __future__ import annotations

import json
import re
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import orchestrator as orch
from .ai import AIConfig
from .fixtures import FixtureError, list_cases, load_case
from .logrefs import parse_log
from .orchestrator import RunnerFailure
from .schema import SnapshotError, normalize_snapshot
from .store import Store

STATIC_DIR = Path(__file__).resolve().parent.parent / "app" / "static"
MAX_BODY_BYTES = 2_000_000


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _case_id_from_path(path: str) -> str | None:
    match = re.fullmatch(r"/api/cases/([A-Za-z0-9._-]+)(?:/([a-z-]+))?", path)
    if not match:
        return None
    return match.group(1)


class Handler(BaseHTTPRequestHandler):
    server_version = "ConfigReplay/0.1"

    # -- plumbing -----------------------------------------------------------
    def log_message(self, fmt: str, *args: Any) -> None:  # quieter default logging
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, content_type: str) -> None:
        if not path.is_file():
            self._send_json(404, {"error": "not found"})
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length < 0:
            raise ApiError(400, "invalid Content-Length")
        if length > MAX_BODY_BYTES:
            raise ApiError(413, "request body too large")
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ApiError(400, f"invalid JSON body: {exc}") from exc
        if not isinstance(data, dict):
            raise ApiError(400, "JSON body must be an object")
        return data

    def _dispatch(self, method: str) -> None:
        try:
            path = self.path.split("?", 1)[0]
            if method == "GET" and path in {"/", "/index.html"}:
                self._send_file(STATIC_DIR / "index.html", "text/html; charset=utf-8")
                return
            if method == "GET" and path == "/app.js":
                self._send_file(STATIC_DIR / "app.js", "text/javascript; charset=utf-8")
                return
            if method == "GET" and path == "/styles.css":
                self._send_file(STATIC_DIR / "styles.css", "text/css; charset=utf-8")
                return
            if method == "GET" and path == "/api/health":
                self._send_json(200, {
                    "runner": orch.runner_availability(),
                    "ai": AIConfig.from_env().public_status(),
                    "cases": len(list_cases()),
                    "data_dir": str(Store().root),
                })
                return
            if method == "GET" and path == "/api/cases":
                self._send_json(200, {"cases": orch.available_cases()})
                return
            if method == "GET" and path.startswith("/api/cases/"):
                case_id = _case_id_from_path(path)
                if not case_id:
                    raise ApiError(404, "unknown route")
                self._send_json(200, orch.session_view(case_id))
                return
            if method == "POST" and path.startswith("/api/cases/"):
                case_id = _case_id_from_path(path)
                if not case_id:
                    raise ApiError(404, "unknown route")
                action = path.rsplit("/", 1)[-1]
                body = self._body()
                if action == "capture":
                    force = bool(body.get("force", False))
                    session = orch.capture_session(case_id, force=force)
                    self._send_json(200, {"captured": True, "captured_at": session.get("captured_at"),
                                          "view": orch.session_view(case_id)})
                    return
                if action == "diagnose":
                    mode = str(body.get("mode", "auto"))
                    if mode not in {"auto", "ai", "heuristic"}:
                        raise ApiError(400, "mode must be auto, ai or heuristic")
                    record = orch.diagnose_session(case_id, mode=mode)
                    self._send_json(200, {"diagnosis": record, "view": orch.session_view(case_id)})
                    return
                if action == "verify":
                    change_id = body.get("change_id")
                    if not isinstance(change_id, str) or not change_id:
                        raise ApiError(400, "change_id is required")
                    run = orch.verify_change(case_id, change_id)
                    self._send_json(200, {"run": {k: v for k, v in run.items() if k != "stdout"},
                                          "view": orch.session_view(case_id)})
                    return
                if action == "rerun-failing":
                    run = orch.rerun_failing(case_id)
                    self._send_json(200, {"run": {k: v for k, v in run.items() if k != "stdout"},
                                          "view": orch.session_view(case_id)})
                    return
                raise ApiError(404, "unknown action")
            if method == "POST" and path == "/api/import":
                body = self._body()
                session = orch.import_session(body)
                self._send_json(200, {"case_id": session["case_id"], "view": orch.session_view(session["case_id"])})
                return
            if method == "POST" and path.startswith("/api/reset/"):
                case_id = path.rsplit("/", 1)[-1]
                orch.reset_session(case_id)
                self._send_json(200, {"reset": case_id})
                return
            raise ApiError(404, "unknown route")
        except ApiError as exc:
            self._send_json(exc.status, {"error": exc.message})
        except (FixtureError, SnapshotError, RunnerFailure) as exc:
            self._send_json(422, {"error": str(exc)})
        except BrokenPipeError:
            pass
        except Exception as exc:  # pragma: no cover - defensive
            traceback.print_exc()
            self._send_json(500, {"error": f"internal error: {exc}"})

    def do_GET(self) -> None:  # noqa: N802
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")


def serve(host: str = "127.0.0.1", port: int = 8777) -> None:
    httpd = ThreadingHTTPServer((host, port), Handler)
    print(f"Config Replay listening on http://{host}:{port}  (data: {Store().root})", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    import os

    serve(host=os.environ.get("CFG_HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8777")))
