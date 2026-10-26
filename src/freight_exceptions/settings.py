"""Database settings read from environment variables. A missing variable is an error."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, replace
from urllib.parse import quote


class SettingsError(Exception):
    pass


def _required(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "")
    if not value:
        raise SettingsError(f"missing required environment variable: {name}")
    return value


@dataclass(frozen=True)
class DbSettings:
    db: str
    user: str
    password: str
    host: str
    port: int

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "DbSettings":
        env = os.environ if env is None else env
        port_text = _required(env, "POSTGRES_PORT")
        try:
            port = int(port_text)
        except ValueError:
            raise SettingsError(f"POSTGRES_PORT must be an integer, got {port_text!r}") from None
        return cls(
            db=_required(env, "POSTGRES_DB"),
            user=_required(env, "POSTGRES_USER"),
            password=_required(env, "POSTGRES_PASSWORD"),
            host=_required(env, "POSTGRES_HOST"),
            port=port,
        )

    @property
    def url(self) -> str:
        return (
            f"postgresql://{quote(self.user, safe='')}:{quote(self.password, safe='')}"
            f"@{self.host}:{self.port}/{self.db}"
        )

    @property
    def sqlalchemy_url(self) -> str:
        return self.url.replace("postgresql://", "postgresql+psycopg://", 1)

    def with_db(self, name: str) -> "DbSettings":
        return replace(self, db=name)


@dataclass(frozen=True)
class TemporalSettings:
    """Where the case workflow runs (M15.1, ADR-037). No defaults."""

    address: str
    task_queue: str

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "TemporalSettings":
        env = os.environ if env is None else env
        return cls(
            address=_required(env, "TEMPORAL_ADDRESS"),
            task_queue=_required(env, "TEMPORAL_TASK_QUEUE"),
        )
