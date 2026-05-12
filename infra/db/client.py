from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping


@dataclass(frozen=True)
class DBConfig:
    engine: str
    uri_env: str
    username_env: str
    password_env: str
    database_env: str
    uri_default: str
    username_default: str
    password_default: str
    database_default: str = "neo4j"
    max_connection_pool_size: int = 20
    connect_timeout_sec: int = 5
    encrypted: bool = False

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "DBConfig":
        engine = _require_non_empty_string(payload.get("engine"), "engine").lower()
        if engine != "neo4j":
            raise ValueError("infra/db currently only supports engine='neo4j'")
        return cls(
            engine="neo4j",
            uri_env=_require_non_empty_string(payload.get("uri_env"), "uri_env"),
            username_env=_require_non_empty_string(payload.get("username_env"), "username_env"),
            password_env=_require_non_empty_string(payload.get("password_env"), "password_env"),
            database_env=_require_non_empty_string(payload.get("database_env"), "database_env"),
            uri_default=_require_non_empty_string(payload.get("uri_default"), "uri_default"),
            username_default=_require_non_empty_string(payload.get("username_default"), "username_default"),
            password_default=_require_non_empty_string(payload.get("password_default"), "password_default"),
            database_default=_require_non_empty_string(payload.get("database_default", "neo4j"), "database_default"),
            max_connection_pool_size=_coerce_positive_int(
                payload.get("max_connection_pool_size", 20), "max_connection_pool_size"
            ),
            connect_timeout_sec=_coerce_positive_int(payload.get("connect_timeout_sec", 5), "connect_timeout_sec"),
            encrypted=bool(payload.get("encrypted", False)),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "engine": self.engine,
            "uri_env": self.uri_env,
            "username_env": self.username_env,
            "password_env": self.password_env,
            "database_env": self.database_env,
            "uri_default": self.uri_default,
            "username_default": self.username_default,
            "password_default": self.password_default,
            "database_default": self.database_default,
            "max_connection_pool_size": self.max_connection_pool_size,
            "connect_timeout_sec": self.connect_timeout_sec,
            "encrypted": self.encrypted,
        }

    def resolve_uri(self) -> str:
        return os.getenv(self.uri_env, self.uri_default)

    def resolve_username(self) -> str:
        return os.getenv(self.username_env, self.username_default)

    def resolve_password(self) -> str:
        return os.getenv(self.password_env, self.password_default)

    def resolve_database(self) -> str:
        return os.getenv(self.database_env, self.database_default)


class DBClient:
    """
    Lightweight DB infrastructure wrapper.

    Current scope:
    - Load typed Neo4j config (env key + default fallback pattern).
    - Offer connect/close lifecycle metadata and healthcheck payload.
    - Avoid hard dependency on Neo4j driver until business persistence layer lands.
    """

    def __init__(self, config: DBConfig) -> None:
        self.config = config
        self._connected = False

    @classmethod
    def from_json(cls, config_path: str | Path | None = None) -> "DBClient":
        return cls(load_db_config(config_path))

    @property
    def connected(self) -> bool:
        return self._connected

    def connect(self) -> dict[str, Any]:
        self._connected = True
        resolved = self._resolved_connection_info()
        return {
            "connected": True,
            "engine": self.config.engine,
            "uri": resolved["uri"],
            "database": resolved["database"],
            "username": resolved["username"],
            "auth_configured": bool(resolved["password"]),
            "max_connection_pool_size": self.config.max_connection_pool_size,
        }

    def healthcheck(self) -> dict[str, Any]:
        resolved = self._resolved_connection_info()
        return {
            "ok": self._connected,
            "engine": self.config.engine,
            "uri": resolved["uri"],
            "database": resolved["database"],
            "username": resolved["username"],
            "auth_configured": bool(resolved["password"]),
            "max_connection_pool_size": self.config.max_connection_pool_size,
            "connect_timeout_sec": self.config.connect_timeout_sec,
            "encrypted": self.config.encrypted,
            "env_keys": {
                "uri_env": self.config.uri_env,
                "username_env": self.config.username_env,
                "password_env": self.config.password_env,
                "database_env": self.config.database_env,
            },
        }

    def close(self) -> None:
        self._connected = False

    def _resolved_connection_info(self) -> dict[str, str]:
        return {
            "uri": self.config.resolve_uri(),
            "username": self.config.resolve_username(),
            "password": self.config.resolve_password(),
            "database": self.config.resolve_database(),
        }


def load_db_config(config_path: str | Path | None = None) -> DBConfig:
    path = Path(config_path) if config_path is not None else Path(__file__).resolve().parent / "config.json"
    payload = _load_json_object(path)
    return DBConfig.from_dict(payload)


def _load_json_object(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        payload = json.load(stream)
    if not isinstance(payload, dict):
        raise TypeError(f"json root must be object: {path}")
    return payload


def _require_non_empty_string(raw: Any, field_name: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return raw.strip()


def _coerce_positive_int(raw: Any, field_name: str) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be a positive integer") from exc
    if value <= 0:
        raise ValueError(f"{field_name} must be a positive integer")
    return value


def _run_self_test() -> int:
    report: dict[str, Any]
    try:
        config = load_db_config()
        client = DBClient(config)
        connect_result = client.connect()
        health_result = client.healthcheck()
        client.close()
        checks = {
            "engine_is_neo4j": config.engine == "neo4j",
            "connected_after_connect": bool(connect_result.get("connected", False)),
            "health_ok_after_connect": bool(health_result.get("ok", False)),
            "closed_after_close": client.connected is False,
            "uri_present": bool(health_result.get("uri")),
            "database_present": bool(health_result.get("database")),
        }
        passed = all(checks.values())
        report = {
            "ok": passed,
            "module": "infra.db.client",
            "checks": checks,
            "engine": config.engine,
            "uri": health_result.get("uri"),
            "database": health_result.get("database"),
            "auth_configured": health_result.get("auth_configured"),
        }
    except Exception as exc:
        report = {
            "ok": False,
            "module": "infra.db.client",
            "error": f"{type(exc).__name__}: {exc}",
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(_run_self_test())
