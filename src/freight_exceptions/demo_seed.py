"""Seed the demo database (M17.1, ADR-042). Run by the compose `seed` service:

    uv run python -m freight_exceptions.demo_seed --synthetic /demo/synthetic/v1

Generates the synthetic set if it is missing (and checks it against data/synthetic/v1.sha256),
then stores five cases through the same deterministic path as POST /cases. No model call and no
Temporal workflow. A case that already exists is skipped, so a second run changes nothing."""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.orm import Session

from .case_store import save_case
from .repositories import CaseRepository, RateRepository
from .settings import DbSettings
from .synth import generate, manifest_hash
from .workflow import Case, State, investigate, load_scenario, propose

ROOT = Path(__file__).resolve().parents[2]
# Same value as the API's EXCEPTION_TYPE (a test pins them together).
EXCEPTION_TYPE = "CUSTOMS_HOLD"
SEED = 42
COUNT = 200


class DataHashMismatch(Exception):
    pass


@dataclass(frozen=True)
class DemoCase:
    case_ref: str
    folder: str  # under data/ for the golden case, under the synthetic set for the others
    golden: bool = False


DEMO_CASES = (
    DemoCase("DEMO-0001", "scenario_zxou8849202", golden=True),
    DemoCase("DEMO-0002", "bundle_0001"),
    DemoCase("DEMO-0003", "bundle_0004"),
    DemoCase("DEMO-0004", "bundle_0005"),
    DemoCase("DEMO-0005", "bundle_0014"),
)


def _expected_hash(expect_file: Path) -> str:
    return expect_file.read_text(encoding="utf-8").split()[0]


def ensure_data(synthetic: Path, expect_file: Path, seed: int = SEED, count: int = COUNT) -> str:
    """'present' if the folder's manifest already has the repository's hash, else generate it and
    check again. The expected hash is only read, never written; a mismatch raises."""
    want = _expected_hash(expect_file)
    if (synthetic / "MANIFEST.sha256").is_file() and manifest_hash(synthetic) == want:
        return "present"
    got = generate(synthetic, seed, count)
    if got != want:
        raise DataHashMismatch(
            f"generated synthetic set does not match {expect_file}: expected {want}, got {got}"
        )
    return "generated"


def _expected_state(demo: DemoCase, folder: Path) -> str:
    if demo.golden:
        return State.AWAITING_APPROVAL.value
    truth = json.loads((folder / "ground_truth.json").read_text(encoding="utf-8"))
    return truth["expected_state"]


def seed(session: Session, data_dir: Path, synthetic: Path) -> list[str]:
    """Store the demo cases that are not there yet; returns their case_refs. The caller commits,
    so a failure part way leaves nothing behind."""
    cases = CaseRepository(session)
    rates = RateRepository(session).table()
    created: list[str] = []
    for demo in DEMO_CASES:
        if cases.get(demo.case_ref) is not None:
            continue
        folder = data_dir / demo.folder if demo.golden else synthetic / demo.folder
        scenario = load_scenario(folder)
        as_of = date.fromisoformat(scenario["shipment"]["as_of"])
        case = Case(demo.case_ref, scenario["shipment"]["container_no"], EXCEPTION_TYPE)
        investigate(case, scenario, rates, data_dir / "tariff_tree_subset.json", as_of)
        if case.state == State.INVESTIGATING:
            propose(case, scenario)
        want = _expected_state(demo, folder)
        if case.state.value != want:
            raise ValueError(f"{demo.case_ref}: state {case.state.value}, expected {want}")
        name = demo.folder if demo.golden else f"synthetic/v1/{demo.folder}"
        save_case(session, demo.case_ref, name, scenario, case, as_of, actor="demo_seed")
        created.append(demo.case_ref)
    return created


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Seed the demo database")
    ap.add_argument("--synthetic", required=True, help="where the generated set lives")
    ap.add_argument("--data", default=str(ROOT / "data"))
    args = ap.parse_args(argv)
    data_dir, synthetic = Path(args.data), Path(args.synthetic)

    print(f"synthetic data: {ensure_data(synthetic, data_dir / 'synthetic' / 'v1.sha256')}")
    engine = sa.create_engine(DbSettings.from_env().sqlalchemy_url)
    with Session(engine) as session:
        created = seed(session, data_dir, synthetic)
        session.commit()
    engine.dispose()
    print(f"seeded {len(created)} new demo case(s): {', '.join(created) or 'none (already there)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
