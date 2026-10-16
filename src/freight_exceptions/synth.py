"""Seeded synthetic bundle generator (test oracle for reconciliation and D&D checks).

    uv run python -m freight_exceptions.synth --seed 42 --count 200 --out data/synthetic/v1

Each bundle has the folder layout of data/scenario_mscu8849201 plus an arrival notice and a
ground_truth.json. 60 % of bundles are clean (some with a negative control), 40 % carry one
injected error. Same seed and count give byte-identical files; MANIFEST.sha256 lists every
file's hash, and the hash of the manifest is the data-set hash.

All names and numbers are invented. Container owner codes start with ZX; parties are
"Example ...". The D&D total is a day-by-day tier sum written here, not settlement.py, so the
two implementations check each other. No rate is generated: HTS codes are the two with rates
in data/rates.json."""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import random
import shutil
import string
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

from .containers import check_digit

GENERATOR_VERSION = "synth-v1"
ERROR_SHARE_PCT = 40
CONTROL_EVERY = 4  # every 4th clean bundle gets a negative control

ERROR_TYPES = {
    "WEIGHT_TRANSPOSED": "WEIGHT_VARIANCE",
    "HTS_SWAPPED": "HTS_MISMATCH",
    "QUANTITY_CHANGED": "QUANTITY_MISMATCH",
    "FREE_TIME_WRONG": "FREE_TIME_MISMATCH",
    "FMC_STATEMENT_MISSING": "MISSING_CONTENT",
    "INVOICE_LATE": "LATE_ISSUE",
    "HOUSE_BL_MISSING": "WAITING_DOCS",
}
DD_ERRORS = {"FREE_TIME_WRONG", "FMC_STATEMENT_MISSING", "INVOICE_LATE"}
NEGATIVE_CONTROLS = ("CONSIGNEE_FORMAT", "CONTAINER_SPACED")

PRODUCTS = [
    {
        "hts": "8471.50.0150",
        "sibling": "8471.30.0100",
        "description": "Rack-mount server with {cpu} processors and {mem} GB memory, "
        "no keyboard or display, for data centre use",
        "invoice_text": "Rack-mount server, {cpu}, {mem}GB",
        "attributes": {
            "portable": False,
            "has_keyboard": False,
            "has_display": False,
            "presented_as_system": False,
            "has_crt": False,
        },
        "unit_kg": (30, 50),
        "qty": (5, 60),
        "unit_cents": (300000, 900000),
    },
    {
        "hts": "8471.30.0100",
        "sibling": "8471.50.0150",
        "description": "Laptop notebook computer with {cpu} processor, {mem} GB memory, "
        "integrated keyboard and display, battery powered, portable",
        "invoice_text": "Laptop computer, {cpu}, {mem}GB",
        "attributes": {"portable": True, "has_keyboard": True, "has_display": True},
        "unit_kg": (2, 3),
        "qty": (50, 400),
        "unit_cents": (40000, 250000),
    },
]
CPUS = ["2 Xeon", "1 Xeon", "2 EPYC", "Core i7", "Ryzen 7"]
MEMORY = [16, 32, 64, 128, 256, 512]
ORIGINS = ["VN", "MY", "TH"]
FMC_STATEMENT = "The charges on this invoice are consistent with 46 CFR Part 541."
FREE_DAYS = [3, 4, 5, 7]
TIER1_RATES = ["150", "175", "200"]
TIER2_RATES = ["300", "350"]
DOC_FILES = {
    "commercial_invoice": "01_commercial_invoice.json",
    "packing_list": "02_packing_list.json",
    "house_bl": "03_house_bl.json",
    "entry_summary_draft": "04_entry_summary_draft.json",
    "arrival_notice": "05_arrival_notice.json",
}


def _dump(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, indent=1, sort_keys=True, ensure_ascii=True) + "\n"
    path.write_bytes(text.encode("utf-8"))


def _money(cents: int) -> str:
    return str((Decimal(cents) / 100).quantize(Decimal("0.01")))


def _container(rng: random.Random) -> str:
    first10 = "ZX" + rng.choice(string.ascii_uppercase) + "U" + f"{rng.randrange(10**6):06d}"
    return first10 + str(check_digit(first10))


def _transpositions(w: int) -> list[int]:
    """Digit orders of w that the weight rule must flag: > 50 kg and > 2 % away."""
    out = set()
    for p in itertools.permutations(str(w)):
        if p[0] == "0":
            continue
        v = int("".join(p))
        if v != w and abs(v - w) > 50 and abs(v - w) * 100 > 2 * w:
            out.add(v)
    return sorted(out)


def _tier_total(tiers: list[dict], days: int) -> Decimal:
    total = Decimal("0")
    for day in range(1, days + 1):
        for t in tiers:
            if t["from_day"] <= day and (t["to_day"] is None or day <= t["to_day"]):
                total += Decimal(t["rate_per_day"])
                break
    return total.quantize(Decimal("0.01"))


def _field(rng: random.Random, value: Any, x: int, y: int, w: int = 120) -> dict:
    dx, dy = rng.randint(-8, 8), rng.randint(-6, 6)
    return {
        "value": value,
        "page": 1,
        "bbox": [x + dx, y + dy, x + dx + w, y + dy + 14],
        "confidence": rng.randint(90, 99) / 100,
    }


def _plan(seed: int, count: int) -> dict[int, tuple[Optional[str], Optional[str]]]:
    """bundle index -> (error type, negative control); fixed by the seed."""
    order = list(range(1, count + 1))
    random.Random(f"{seed}:plan").shuffle(order)
    n_err = count * ERROR_SHARE_PCT // 100
    errors = sorted(order[:n_err])
    clean = sorted(order[n_err:])
    types = list(ERROR_TYPES)
    plan: dict[int, tuple[Optional[str], Optional[str]]] = {}
    for k, i in enumerate(errors):
        plan[i] = (types[k % len(types)], None)
    for k, i in enumerate(clean):
        ctrl = NEGATIVE_CONTROLS[(k // CONTROL_EVERY) % 2] if k % CONTROL_EVERY == 0 else None
        plan[i] = (None, ctrl)
    return plan


def _bundle(
    seed: int, i: int, error: Optional[str], control: Optional[str]
) -> tuple[dict[str, Any], dict]:
    rng = random.Random(f"{seed}:{i}")
    prod = PRODUCTS[rng.randrange(len(PRODUCTS))]
    cpu, mem = rng.choice(CPUS), rng.choice(MEMORY)
    qty = rng.randint(*prod["qty"])
    unit_kg = rng.randint(*prod["unit_kg"])
    packaging = rng.randint(20, 200)
    gross = qty * unit_kg + packaging
    while not _transpositions(gross):
        gross += 1
        packaging += 1
    net = gross - packaging
    value = _money(qty * rng.randint(*prod["unit_cents"]))
    container = _container(rng)
    origin = rng.choice(ORIGINS)
    n = rng.randrange(1, 1000)
    consignee = f"Example Importer {n} LLC"
    shipper = f"Example Shipper {rng.randrange(1, 1000)} Co"
    house_bl = f"HBL-SYN-{i:05d}"
    master_bl = f"EXOC{rng.randrange(10**7):07d}"
    entry_no = f"EXM-{rng.randrange(10**7):07d}-{rng.randrange(10)}"

    discharge = date(2026, 9, 1) + timedelta(days=rng.randint(0, 60))
    entry_date = discharge + timedelta(days=rng.randint(0, 3))
    free_days = rng.choice(FREE_DAYS)
    lfd = discharge + timedelta(days=free_days)
    chargeable = rng.randint(1, 10)
    as_of = lfd + timedelta(days=chargeable)
    tiers = [
        {"from_day": 1, "to_day": 4, "rate_per_day": rng.choice(TIER1_RATES)},
        {"from_day": 5, "to_day": None, "rate_per_day": rng.choice(TIER2_RATES)},
    ]
    invoice_date = as_of + timedelta(days=rng.randint(0, 5))

    truth_fields = {
        "commercial_invoice": {
            "container_no": container,
            "quantity": str(qty),
            "gross_weight_kg": str(gross),
            "total_value_usd": value,
            "hts_code": prod["hts"],
            "country_of_origin": origin,
            "consignee": consignee,
        },
        "packing_list": {
            "container_no": container,
            "quantity": str(qty),
            "gross_weight_kg": str(gross),
            "net_weight_kg": str(net),
        },
        "house_bl": {
            "container_no": container,
            "quantity": str(qty),
            "gross_weight_kg": str(gross),
            "consignee": consignee,
            "country_of_origin": origin,
        },
        "entry_summary_draft": {
            "container_no": container,
            "hts_code": prod["hts"],
            "total_value_usd": value,
            "country_of_origin": origin,
            "consignee": consignee,
        },
        "arrival_notice": {
            "container_no": container,
            "bl_number": master_bl,
            "port_of_discharge": "USLAX",
            "discharged_on": discharge.isoformat(),
            "consignee": consignee,
        },
    }
    shown = {k: dict(v) for k, v in truth_fields.items()}
    injected, controls = [], []

    def inject(doc: str, field: str, new: str) -> None:
        injected.append(
            {
                "type": error,
                "doc": doc,
                "field": field,
                "correct": truth_fields[doc][field],
                "injected": new,
                "expected_finding": ERROR_TYPES[error],
            }
        )
        shown[doc][field] = new

    if error == "WEIGHT_TRANSPOSED":
        inject("house_bl", "gross_weight_kg", str(rng.choice(_transpositions(gross))))
    elif error == "HTS_SWAPPED":
        inject("entry_summary_draft", "hts_code", prod["sibling"])
    elif error == "QUANTITY_CHANGED":
        delta = rng.randint(1, 5)
        inject("packing_list", "quantity", str(qty + delta if rng.random() < 0.5 else qty - delta))

    if control == "CONSIGNEE_FORMAT":
        shown["house_bl"]["consignee"] = f"EXAMPLE IMPORTER {n}, LLC"
    elif control == "CONTAINER_SPACED":
        shown["packing_list"]["container_no"] = f"{container[:4]} {container[4:10]}-{container[10]}"
    if control:
        doc = "house_bl" if control == "CONSIGNEE_FORMAT" else "packing_list"
        field = "consignee" if control == "CONSIGNEE_FORMAT" else "container_no"
        controls.append(
            {
                "type": control,
                "doc": doc,
                "field": field,
                "correct": truth_fields[doc][field],
                "shown": shown[doc][field],
                "expected_finding": None,
            }
        )

    dd = {
        "invoice_id": f"DD-SYN-{i:05d}",
        "bl_number": master_bl,
        "container_no": container,
        "billed_party_basis": "Consignee named on bill of lading",
        "invoice_date": invoice_date.isoformat(),
        "due_date": (invoice_date + timedelta(days=14)).isoformat(),
        "charge_start": (lfd + timedelta(days=1)).isoformat(),
        "charge_end": as_of.isoformat(),
        "free_time_days": free_days,
        "rates": f"Days 1-4 USD {tiers[0]['rate_per_day']}, day 5+ USD {tiers[1]['rate_per_day']}",
        "total_amount_usd": str(_tier_total(tiers, chargeable)),
        "dispute_contact": "https://carrier.example/dd-disputes",
        "dispute_deadline": (invoice_date + timedelta(days=30)).isoformat(),
        "fmc_compliance_statement": FMC_STATEMENT,
    }
    dd_truth = {"free_time_days": free_days, "invoice_date": dd["invoice_date"]}
    if error in DD_ERRORS:
        if error == "FREE_TIME_WRONG":
            new: Any = free_days - 1
            dd["free_time_days"] = new
        elif error == "FMC_STATEMENT_MISSING":
            new = None
            dd["fmc_compliance_statement"] = None
        else:
            late = as_of + timedelta(days=rng.randint(31, 60))
            new = late.isoformat()
            dd["invoice_date"] = new
            dd["due_date"] = (late + timedelta(days=14)).isoformat()
            dd["dispute_deadline"] = (late + timedelta(days=30)).isoformat()
        field = {
            "FREE_TIME_WRONG": "free_time_days",
            "FMC_STATEMENT_MISSING": "fmc_compliance_statement",
            "INVOICE_LATE": "invoice_date",
        }[error]
        injected.append(
            {
                "type": error,
                "doc": "dd_invoice",
                "field": field,
                "correct": FMC_STATEMENT
                if field == "fmc_compliance_statement"
                else dd_truth[field],
                "injected": new,
                "expected_finding": ERROR_TYPES[error],
            }
        )
    if error == "HOUSE_BL_MISSING":
        injected.append(
            {
                "type": error,
                "doc": "house_bl",
                "field": None,
                "correct": "present",
                "injected": "absent",
                "expected_finding": ERROR_TYPES[error],
            }
        )

    layout_y = {"commercial_invoice": 120, "packing_list": 110, "house_bl": 150}
    docs = {}
    for doc_type, fields in shown.items():
        if doc_type == "house_bl" and error == "HOUSE_BL_MISSING":
            continue
        y = layout_y.get(doc_type, 90)
        out_fields = {}
        for k, (name, v) in enumerate(fields.items()):
            if name in ("quantity", "gross_weight_kg", "net_weight_kg"):
                v = int(v)  # as the golden scenario: counts and kilograms are JSON integers
            out_fields[name] = _field(rng, v, 60 + (k % 2) * 300, y + k * 40)
        doc_ids = {
            "commercial_invoice": f"CI-SYN-{i:05d}",
            "packing_list": f"PL-SYN-{i:05d}",
            "house_bl": house_bl,
            "entry_summary_draft": f"7501-DRAFT-SYN{i:05d}",
            "arrival_notice": f"AN-SYN-{i:05d}",
        }
        docs[doc_type] = {
            "doc_id": doc_ids[doc_type],
            "doc_type": doc_type,
            "extractor": GENERATOR_VERSION,
            "fields": out_fields,
        }
    if "commercial_invoice" in docs:
        docs["commercial_invoice"]["fields"]["description"] = _field(
            rng, prod["invoice_text"].format(cpu=cpu, mem=mem), 60, 300, 270
        )
        docs["commercial_invoice"]["fields"]["shipper"] = _field(rng, shipper, 60, 80, 220)

    tz = "-07:00"
    files: dict[str, Any] = {
        "shipment.json": {
            "_note": "Synthetic shipment. All names and numbers are invented for testing.",
            "shipment_id": f"SHP-SYN-{i:05d}",
            "container_no": container,
            "house_bl": house_bl,
            "master_bl": master_bl,
            "entry_no": entry_no,
            "entry_date": entry_date.isoformat(),
            "entered_value_usd": value,
            "country_of_origin": origin,
            "port_of_discharge": "USLAX",
            "terminal": "Example Terminal LA",
            "discharged_on": discharge.isoformat(),
            "as_of": as_of.isoformat(),
            "consignee": consignee,
            "shipper": shipper,
        },
        "events.json": [
            {
                "source": "EDI315",
                "source_msg_id": f"315-SYN-{i:05d}",
                "event": "DISCHARGED",
                "occurred_at": f"{discharge.isoformat()}T14:05:00{tz}",
                "container_no": container,
            },
            {
                "source": "ACE_STATUS",
                "source_msg_id": f"ACE-SYN-{i:05d}",
                "event": "HOLD",
                "detail": "Document review",
                "occurred_at": f"{entry_date.isoformat()}T09:12:00{tz}",
                "container_no": container,
            },
        ],
        "contract.json": {
            "contract_id": f"SC-SYN-{i:05d}",
            "carrier": "Example Ocean Carrier",
            "free_time": {
                "free_days": free_days,
                "starts": "day_after_discharge",
                "exclude_weekends": False,
                "tiers": tiers,
            },
        },
        "dd_invoice.json": dd,
        "product_facts.json": {
            "description": prod["description"].format(cpu=cpu, mem=mem),
            "attributes": {**prod["attributes"], "unit_weight_kg": unit_kg},
        },
    }
    for doc_type, d in docs.items():
        files[f"documents/{DOC_FILES[doc_type]}"] = d

    truth = {
        "bundle_id": f"bundle_{i:04d}",
        "seed": seed,
        "generator_version": GENERATOR_VERSION,
        "fields": truth_fields,
        "dd_invoice": dd_truth,
        "injected": injected,
        "negative_controls": controls,
        "expected_findings": sorted(
            {x["expected_finding"] for x in injected if x["type"] not in DD_ERRORS}
            - {"WAITING_DOCS"}
        ),
        "expected_dd_defects": [ERROR_TYPES[error]] if error in DD_ERRORS else [],
        "expected_state": "WAITING_DOCS" if error == "HOUSE_BL_MISSING" else "AWAITING_APPROVAL",
    }
    return files, truth


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def manifest_hash(out: str | Path) -> str:
    return _sha((Path(out) / "MANIFEST.sha256").read_bytes())


def generate(out: str | Path, seed: int = 42, count: int = 200) -> str:
    """Write `count` bundles to `out` (replacing earlier generator output) and return the
    data-set hash. A folder holding anything else is refused, never deleted."""
    out = Path(out)
    if out.exists():
        foreign = [
            p.name
            for p in out.iterdir()
            if not (p.name == "MANIFEST.sha256" or (p.is_dir() and p.name.startswith("bundle_")))
        ]
        if foreign:
            raise ValueError(f"{out} is not a generator folder (contains {sorted(foreign)})")
        for p in out.glob("bundle_*"):
            shutil.rmtree(p)
    out.mkdir(parents=True, exist_ok=True)

    for i, (error, control) in sorted(_plan(seed, count).items()):
        files, truth = _bundle(seed, i, error, control)
        folder = out / f"bundle_{i:04d}"
        for name, obj in files.items():
            _dump(folder / name, obj)
        _dump(folder / "ground_truth.json", truth)

    lines = [
        f"{_sha(p.read_bytes())}  {p.relative_to(out).as_posix()}\n"
        for p in sorted(out.rglob("*"), key=lambda p: p.relative_to(out).as_posix())
        if p.is_file() and p.name != "MANIFEST.sha256"
    ]
    (out / "MANIFEST.sha256").write_bytes("".join(lines).encode("utf-8"))
    return manifest_hash(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Generate synthetic freight exception bundles")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--count", type=int, default=200)
    ap.add_argument("--out", default="data/synthetic/v1")
    ap.add_argument("--expect", default=None, help="file whose first word is the expected hash")
    args = ap.parse_args(argv)
    h = generate(args.out, args.seed, args.count)
    print(f"{h}  {args.out} (seed={args.seed}, count={args.count}, {GENERATOR_VERSION})")
    if args.expect:
        want = Path(args.expect).read_text(encoding="utf-8").split()[0]
        if h != want:
            print(f"MISMATCH: expected {want}")
            return 1
        print("OK: matches " + args.expect)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
