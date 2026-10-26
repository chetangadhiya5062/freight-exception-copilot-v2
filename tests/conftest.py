"""Shared fixtures: paths to the synthetic data, the effective-dated rate table, and a
throwaway `freight_test` database on the compose (or CI) Postgres server.

Database tests skip, with a printed reason, only when POSTGRES_* is unset. With REQUIRE_DB=1
(CI) a missing variable fails the run instead, so CI can never pass by skipping them.
A database that is down always fails loudly."""

import os
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session

from freight_exceptions.rates import RateTable
from freight_exceptions.settings import DbSettings

DATA = Path(__file__).resolve().parent.parent / "data"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
TEST_DB = "freight_test"
RACE_DB = "freight_test_race"
REQUIRED = ("POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_HOST", "POSTGRES_PORT")


@pytest.fixture(scope="session")
def data_dir() -> Path:
    return DATA


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    return FIXTURES


@pytest.fixture(scope="session")
def scenario_dir(data_dir: Path) -> Path:
    return data_dir / "scenario_zxou8849202"


@pytest.fixture(scope="session")
def rates(data_dir: Path) -> RateTable:
    return RateTable.load(data_dir / "rates.json")


def _alembic_config(url: str) -> Config:
    cfg = Config("alembic.ini")
    cfg.cmd_opts = type("Opts", (), {"x": [f"url={url}"]})()
    return cfg


@pytest.fixture(scope="session")
def test_url():
    missing = [n for n in REQUIRED if not os.environ.get(n)]
    if missing:
        if os.environ.get("REQUIRE_DB") == "1":
            pytest.fail(f"REQUIRE_DB=1 but env vars not set: {', '.join(missing)}")
        pytest.skip("POSTGRES_* env vars not set; source .env to run database tests")
    base = DbSettings.from_env()
    admin = sa.create_engine(base.sqlalchemy_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:  # no try/except: a down database must fail loudly
        c.execute(sa.text(f"DROP DATABASE IF EXISTS {TEST_DB}"))
        c.execute(sa.text(f"CREATE DATABASE {TEST_DB}"))
    url = base.with_db(TEST_DB).sqlalchemy_url
    yield url
    with admin.connect() as c:
        c.execute(sa.text(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)"))
    admin.dispose()


@pytest.fixture(scope="session")
def engine(test_url):
    command.upgrade(_alembic_config(test_url), "head")
    eng = sa.create_engine(test_url)
    yield eng
    eng.dispose()


@pytest.fixture(scope="session")
def race_engine(test_url):
    """A second throwaway database whose rows are really committed (two-session race tests).
    Audit rows are append-only, so they could not be cleaned out of `freight_test`."""
    base = DbSettings.from_env()
    admin = sa.create_engine(base.sqlalchemy_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(sa.text(f"DROP DATABASE IF EXISTS {RACE_DB} WITH (FORCE)"))
        c.execute(sa.text(f"CREATE DATABASE {RACE_DB}"))
    url = base.with_db(RACE_DB).sqlalchemy_url
    command.upgrade(_alembic_config(url), "head")
    eng = sa.create_engine(url)
    yield eng
    eng.dispose()
    with admin.connect() as c:
        c.execute(sa.text(f"DROP DATABASE IF EXISTS {RACE_DB} WITH (FORCE)"))
    admin.dispose()


@pytest.fixture(scope="session")
def alembic_cfg(test_url) -> Config:
    return _alembic_config(test_url)


@pytest.fixture
def conn(engine):
    """A transaction that is always rolled back, so tests do not see each other's rows."""
    with engine.connect() as c:
        trans = c.begin()
        yield c
        trans.rollback()


@pytest.fixture
def session(conn):
    """An ORM session inside the rolled-back transaction; commits become savepoints."""
    with Session(bind=conn, join_transaction_mode="create_savepoint") as s:
        yield s


TEMPORAL_BIN = (
    Path(__file__).resolve().parent.parent / ".temporal" / "1.40.0" / "temporal-test-server"
)


@pytest.fixture(scope="session")
def temporal_binary() -> str:
    """The pinned time-skipping test server (`make temporal-test-server`). Skips with a reason
    when it is missing; with REQUIRE_TEMPORAL=1 (CI) a missing binary fails the run instead."""
    if not TEMPORAL_BIN.is_file():
        if os.environ.get("REQUIRE_TEMPORAL") == "1":
            pytest.fail(
                "REQUIRE_TEMPORAL=1 but .temporal/1.40.0 is missing: make temporal-test-server"
            )
        pytest.skip("temporal test server missing; run `make temporal-test-server`")
    return str(TEMPORAL_BIN)
