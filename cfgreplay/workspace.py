"""Turn a fixture variant plus one supported change into a concrete run config.

An ``EnvConfig`` is everything the Docker runner needs: a base image, an
ordered list of pinned packages, and a dict of environment variables. Applying
a supported change produces a *new* EnvConfig; the original failing config is
never mutated, which is what lets the UI compare baseline / failing /
verification runs side by side.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .fixtures import change_by_id
from .schema import normalize_package_name


@dataclass(frozen=True)
class EnvConfig:
    base_image: str
    install: tuple[str, ...] = ()
    env: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"base_image": self.base_image, "install": list(self.install), "env": dict(self.env)}

    @property
    def fingerprint(self) -> str:
        return "|".join([self.base_image, *self.install, *[f"{k}={self.env[k]}" for k in sorted(self.env)]])


def env_config_from_variant(variant: dict[str, Any]) -> EnvConfig:
    return EnvConfig(
        base_image=variant["base_image"],
        install=tuple(variant.get("install", [])),
        env={str(k): str(v) for k, v in (variant.get("env") or {}).items()},
    )


def _replace_pin(install: tuple[str, ...], package: str, version: str) -> tuple[str, ...]:
    target = normalize_package_name(package)
    out: list[str] = []
    replaced = False
    for entry in install:
        name = normalize_package_name(entry.split("==")[0].split("=")[0].split(">")[0].split("<")[0])
        if name == target:
            out.append(f"{target}=={version}")
            replaced = True
        else:
            out.append(entry)
    if not replaced:
        out.append(f"{target}=={version}")
    return tuple(out)


def apply_change(config: EnvConfig, change: dict[str, Any]) -> EnvConfig:
    """Return a new EnvConfig with one supported change applied."""
    kind = change["kind"]
    if kind == "package_pin":
        return EnvConfig(
            base_image=config.base_image,
            install=_replace_pin(config.install, change["package"], change["version"]),
            env=dict(config.env),
        )
    if kind == "env_var":
        env = dict(config.env)
        env[change["env_key"]] = str(change["value"])
        return EnvConfig(base_image=config.base_image, install=config.install, env=env)
    if kind in {"python_version", "base_image"}:
        return EnvConfig(base_image=change["base_image"], install=config.install, env=dict(config.env))
    raise ValueError(f"unsupported change kind {kind!r}")


def apply_change_id(case: dict[str, Any], config: EnvConfig, change_id: str) -> tuple[EnvConfig, dict[str, Any]]:
    change = change_by_id(case, change_id)
    return apply_change(config, change), change


def describe_change_effect(config: EnvConfig, applied: EnvConfig, change: dict[str, Any]) -> dict[str, str]:
    """Human-readable one-liner describing what this change alters."""
    if change["kind"] == "package_pin":
        return {"text": f"packages.{change['package']}: {_pin_of(config, change['package']) or '(absent)'} → {change['version']}"}
    if change["kind"] == "env_var":
        return {"text": f"{change['target']['section']}.{change['env_key']}: "
                        f"{config.env.get(change['env_key'], '(unset)')} → {change['value']}"}
    return {"text": f"base image: {config.base_image} → {applied.base_image}"}


def _pin_of(config: EnvConfig, package: str) -> str | None:
    target = normalize_package_name(package)
    for entry in config.install:
        if normalize_package_name(entry.split("==")[0]) == target:
            return entry.split("==", 1)[1] if "==" in entry else entry
    return None


def rerun_environment(case: dict[str, Any], change_id: str | None) -> dict[str, Any]:
    """Public, server-defined view of the environment a rerun will use."""
    failing = env_config_from_variant(case["variants"]["failing"])
    if change_id is None:
        applied, change, effect = failing, None, None
    else:
        applied, change = apply_change_id(case, failing, change_id)
        effect = describe_change_effect(failing, applied, change)
    return {
        "case_id": case["id"],
        "change_id": change_id,
        "change": change,
        "effect": effect,
        "environment": applied.to_dict(),
    }
