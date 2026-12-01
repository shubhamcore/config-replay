"""Narrow Docker runner: one image per environment variant, one test command.

Design constraints (MVP):
  * single-stage ``python:<version>-slim`` image, no user code beyond the
    bundled fixture directory, no network access *inside* the test phase
    beyond what pip needs during image build;
  * the container's memory / pids are capped, the filesystem is read-only
    during the test phase, and a wall-clock timeout kills runaway tests;
  * the effective snapshot is captured *inside* the container by a probe
    script, so the snapshot reflects the environment the test actually saw.

If Docker is missing or cannot run a container, callers receive
``RunnerUnavailable`` and the UI shows "Rerun unavailable".
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PROBE_SCRIPT = r'''
import json, locale, os, platform, subprocess, sys
from importlib import metadata

def pkg_versions():
    out = {}
    for dist in metadata.distributions():
        try:
            name = dist.metadata["Name"]
            version = dist.version
        except Exception:
            continue
        if not name or not version:
            continue
        out[name.lower().replace("_", "-").replace(".", "-")] = version
    return out

setlocale_value = None
try:
    locale.setlocale(locale.LC_ALL, "")
    setlocale_value = ".".join(filter(None, locale.getlocale(locale.LC_TIME))) or "C"
except locale.Error:
    setlocale_value = None

snapshot = {
    "schema_version": 1,
    "captured_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
        .replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    "source": "docker-run",
    "python": {
        "version": platform.python_version(),
        "implementation": platform.python_implementation(),
        "executable": sys.executable,
    },
    "platform": {
        "image": os.environ.get("CFG_IMAGE", ""),
        "os": platform.system() + " " + platform.release(),
        "arch": platform.machine(),
    },
    "packages": pkg_versions(),
    "locale": {
        "LC_ALL": os.environ.get("LC_ALL", ""),
        "LANG": os.environ.get("LANG", ""),
        "preferred_encoding": locale.getpreferredencoding(False),
        "setlocale": setlocale_value,
    },
    "timezone": {
        "TZ": os.environ.get("TZ", ""),
        "resolved": __import__("datetime").datetime.now().astimezone().tzname(),
    },
    "settings": {
        key: value for key, value in os.environ.items() if key.startswith("APP_")
    },
}
print("__CFG_SNAPSHOT__" + json.dumps(snapshot))
'''

SNAPSHOT_MARKER = "__CFG_SNAPSHOT__"


class RunnerUnavailable(RuntimeError):
    """Docker or the runner could not complete the test."""


@dataclass
class RunResult:
    status: str                     # completed | error
    test_outcome: str               # pass | fail | error
    exit_code: int | None
    duration_ms: int
    stdout: str
    stderr: str
    snapshot: dict[str, Any] | None
    runner: str
    image_ref: str | None = None
    command: list[str] = field(default_factory=list)
    note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "test_outcome": self.test_outcome,
            "exit_code": self.exit_code,
            "duration_ms": self.duration_ms,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "snapshot": self.snapshot,
            "runner": self.runner,
            "image_ref": self.image_ref,
            "command": self.command,
            "note": self.note,
        }


class DockerRunner:
    def __init__(self, workdir: Path, timeout_s: int = 180, memory: str = "512m", pids_limit: int = 256):
        self.workdir = Path(workdir)
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.timeout_s = timeout_s
        self.memory = memory
        self.pids_limit = pids_limit

    # -- environment checks -------------------------------------------------
    def docker_bin(self) -> str | None:
        return shutil.which("docker")

    def availability(self) -> dict[str, Any]:
        docker = self.docker_bin()
        if not docker:
            return {"available": False, "reason": "docker CLI not found on PATH"}
        try:
            proc = subprocess.run([docker, "info", "--format", "{{.ServerVersion}}"],
                                  capture_output=True, text=True, timeout=15)
        except (subprocess.TimeoutExpired, OSError) as exc:
            return {"available": False, "reason": f"docker info failed: {exc}"}
        if proc.returncode != 0:
            return {"available": False, "reason": f"docker daemon unreachable: {proc.stderr.strip()[:200]}"}
        return {"available": True, "reason": f"docker server {proc.stdout.strip()}"}

    # -- image build --------------------------------------------------------
    def build_image(self, image_tag: str, base_image: str, install: list[str], fixture_dir: Path) -> str:
        """Build ``image_tag`` = base_image + pip-installed fixture requirements."""
        docker = self.docker_bin()
        if not docker:
            raise RunnerUnavailable("docker CLI not found on PATH")
        dockerfile = (
            f"FROM {base_image}\n"
            "ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1\n"
            "WORKDIR /app\n"
            "COPY . /app\n"
            + ("RUN pip install --no-cache-dir -r /app/.cfgreplay-requirements.txt\n" if install else "")
            + "CMD [\"python\", \"-m\", \"pytest\", \"-q\"]\n"
        )
        context = self.workdir / f"ctx-{uuid.uuid4().hex[:8]}"
        shutil.copytree(fixture_dir, context)
        try:
            (context / "Dockerfile").write_text(dockerfile, encoding="utf-8")
            (context / ".cfgreplay-requirements.txt").write_text(
                "\n".join(install) + ("\n" if install else ""), encoding="utf-8")
            (context / ".dockerignore").write_text("__pycache__/\n*.pyc\n", encoding="utf-8")
            # Build-time pip needs network access; the *test* phase below runs
            # with --network none.
            proc = subprocess.run(
                [docker, "build", "-q", "--network", "host", "-t", image_tag, str(context)],
                capture_output=True, text=True, timeout=max(self.timeout_s, 300),
            )
        finally:
            shutil.rmtree(context, ignore_errors=True)
        if proc.returncode != 0:
            raise RunnerUnavailable(f"docker build failed: {proc.stderr.strip()[-600:]}")
        return image_tag

    # -- test run -----------------------------------------------------------
    def run(self, image_tag: str, command: list[str], env: dict[str, str],
            mount_dir: Path, label: str) -> RunResult:
        docker = self.docker_bin()
        if not docker:
            raise RunnerUnavailable("docker CLI not found on PATH")
        probe_dir = self.workdir / f"probe-{uuid.uuid4().hex[:8]}"
        probe_dir.mkdir(parents=True, exist_ok=True)
        (probe_dir / "probe.py").write_text(PROBE_SCRIPT, encoding="utf-8")
        container_name = f"cfgreplay-{label[:24]}-{uuid.uuid4().hex[:6]}"
        docker_args = [
            docker, "run", "--rm", "--name", container_name,
            "--network", "none",
            f"--memory={self.memory}", f"--pids-limit={self.pids_limit}",
            "--read-only", "--tmpfs", "/tmp:rw,size=64m",
            "-v", f"{Path(mount_dir).resolve()}:/work:ro",
            "-v", f"{probe_dir.resolve()}:/probe:ro",
            "-w", "/work",
            "--entrypoint", "sh",
            image_tag,
            "-c",
            "python /probe/probe.py; printf '\\n__CFG_RUN__\\n'; exec \"$@\"",
            "cfg-run",
            *command,
        ]
        env_args: list[str] = []
        for key, value in sorted(env.items()):
            env_args.extend(["-e", f"{key}={value}"])
        full = docker_args[:2] + env_args + docker_args[2:]
        start = time.monotonic()
        try:
            proc = subprocess.run(full, capture_output=True, text=True, timeout=self.timeout_s)
            exit_code: int | None = proc.returncode
            stdout, stderr = proc.stdout, proc.stderr
            note = None
        except subprocess.TimeoutExpired as exc:
            subprocess.run([docker, "rm", "-f", container_name], capture_output=True, text=True)
            duration = int((time.monotonic() - start) * 1000)
            out = (exc.stdout or b"")
            err = (exc.stderr or b"")
            if isinstance(out, bytes):
                out = out.decode("utf-8", "replace")
            if isinstance(err, bytes):
                err = err.decode("utf-8", "replace")
            return RunResult(
                status="error", test_outcome="error", exit_code=None, duration_ms=duration,
                stdout=out, stderr=err + f"\n[runner] timed out after {self.timeout_s}s",
                snapshot=None, runner="docker", image_ref=image_tag, command=command,
                note="timeout",
            )
        finally:
            shutil.rmtree(probe_dir, ignore_errors=True)
        duration = int((time.monotonic() - start) * 1000)

        snapshot: dict[str, Any] | None = None
        probe_part, _, run_part = stdout.partition("__CFG_RUN__")
        for line in probe_part.splitlines():
            if line.startswith(SNAPSHOT_MARKER):
                try:
                    snapshot = json.loads(line[len(SNAPSHOT_MARKER):])
                except json.JSONDecodeError:
                    snapshot = None
                break
        if snapshot is None:
            return RunResult(
                status="error", test_outcome="error", exit_code=exit_code, duration_ms=duration,
                stdout=run_part.strip("\n"), stderr=stderr or probe_part,
                snapshot=None, runner="docker", image_ref=image_tag, command=command,
                note="probe failed: no snapshot captured",
            )
        return RunResult(
            status="completed",
            test_outcome="pass" if exit_code == 0 else "fail",
            exit_code=exit_code,
            duration_ms=duration,
            stdout=run_part.strip("\n"),
            stderr=stderr.strip("\n"),
            snapshot=snapshot,
            runner="docker",
            image_ref=image_tag,
            command=command,
            note=note,
        )
