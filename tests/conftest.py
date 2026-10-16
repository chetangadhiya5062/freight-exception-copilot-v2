"""Shared fixtures: paths to the synthetic data and the effective-dated rate table."""

from pathlib import Path

import pytest

from freight_exceptions.rates import RateTable

DATA = Path(__file__).resolve().parent.parent / "data"


@pytest.fixture(scope="session")
def data_dir() -> Path:
    return DATA


@pytest.fixture(scope="session")
def scenario_dir(data_dir: Path) -> Path:
    return data_dir / "scenario_mscu8849201"


@pytest.fixture(scope="session")
def rates(data_dir: Path) -> RateTable:
    return RateTable.load(data_dir / "rates.json")
