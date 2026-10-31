"""Gate 3 check (M18.1): one command, one report.

Runs three groups of tests with the real pytest and reads their JUnit files:
  - crash tests (M15.2, tests/test_case_crash.py): zero duplicate writes
  - injection tests (M14.2, tests/test_injection.py): zero unauthorised writes
  - timed proposal run (tests/test_proposal_timing.py): each case under the 5-minute limit
A skipped test counts as a failure (a skipped crash test proves nothing). Exit 0 only if every
group ran, nothing failed, nothing was skipped, and each timed case is under the limit.
The timing uses the scripted fake model (model latency 0). Needs the compose database and the
dev Temporal server (`docker compose up -d --wait db temporal`)."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from decimal import Decimal
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent.parent
LIMIT_S = Decimal(300)
GROUPS = (
    ("crash", "tests/test_case_crash.py"),
    ("injection", "tests/test_injection.py"),
    ("timing", "tests/test_proposal_timing.py"),
)


def run_group(path: str, xml: Path) -> tuple[int, dict[str, int], list[str]]:
    """(pytest exit code, counts, timing properties) from one pytest run."""
    code = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-rs",
            "-o",
            "junit_family=xunit1",
            f"--junitxml={xml}",
            path,
        ],
        cwd=ROOT,
    ).returncode
    counts = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    props: list[str] = []
    if xml.is_file():
        root = ET.parse(xml).getroot()
        for suite in root.iter("testsuite"):
            for key in counts:
                counts[key] += int(suite.get(key, 0))
        props = [
            p.get("value", "") for p in root.iter("property") if p.get("name") == "proposal_seconds"
        ]
    return code, counts, props


def main() -> int:
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        for name, path in GROUPS:
            results[name] = run_group(path, Path(tmp) / f"{name}.xml")

    ok = True
    lines = ["", "== Gate 3 check =="]
    for name, path in GROUPS:
        code, c, _ = results[name]
        passed = c["tests"] - c["failures"] - c["errors"] - c["skipped"]
        good = code == 0 and c["tests"] > 0 and passed == c["tests"]
        ok &= good
        claim = {
            "crash": "0 duplicate writes",
            "injection": "0 unauthorised writes",
            "timing": "all cases under the limit",
        }[name]
        lines.append(
            f"{name:<10} {path}: {passed} passed, {c['failures']} failed, {c['errors']} errors, "
            f"{c['skipped']} skipped -> " + (f"OK ({claim})" if good else "NOT MET")
        )

    props = results["timing"][2]
    seconds = {p.split(":", 1)[0]: Decimal(p.split(":", 1)[1]) for p in props}
    if seconds:
        values = list(seconds.values())
        over = [n for n, s in seconds.items() if s >= LIMIT_S]
        ok &= not over
        lines.append(
            f"timed proposal run: {len(values)} synthetic cases (golden + bundles 1, 3, 4, 5 of "
            f"seed 42); timer = Agent.start() until a proposal waits for a human; "
            f"max {max(values)} s, median {median(values)} s, total {sum(values)} s; "
            f"limit {LIMIT_S} s each"
        )
        lines += [f"  {n}: {s} s" for n, s in seconds.items()]
    else:
        ok = False
        lines.append("timed proposal run: no timings recorded -> NOT MET")
    lines.append("model: scripted fake model, model latency 0 (the claim is for the pipeline)")
    lines.append("Gate 3: " + ("MET" if ok else "NOT MET"))
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
