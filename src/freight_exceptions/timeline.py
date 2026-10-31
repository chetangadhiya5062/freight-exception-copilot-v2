"""Container timeline and delay-cause analysis (M13.3, ADR-021, ADR-034).

Deterministic: no model, no money, no party named. The records come only from the M13.1 TMS and
terminal MCP tools. Only ACTUAL records are facts; PLANNED and ESTIMATED records are shown on the
timeline but never start or confirm a blocker (an OFFERED record can only end the claim "no offer
yet"). A day is a chargeable day only if `settlement.demurrage` says so; this module adds no
day-count rule and no number. When the events do not support one cause, or contradict each other,
the result is "unknown" with the reason (ADR-029): escalate, never guess."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import Enum
from typing import Any, Optional
from zoneinfo import ZoneInfo

from mcp import Client

from freight_exceptions import mcp_schemas as S
from freight_exceptions.settlement import FreeTimeRule, demurrage
from freight_exceptions.tracing import Tracer
from freight_exceptions.workflow import PickupError, picked_up_on

HOLD_TYPES = tuple(t.value for t in S.HoldType)
BLOCKER_TYPES = HOLD_TYPES + ("TERMINAL_NOT_AVAILABLE", "APPOINTMENT", "TERMINAL_GATE")

DAY_RULE = (
    "A terminal-local day counts as blocked if the blocker is active at any time that day "
    "(design choice, ADR-034; no source states a day rule)."
)
ABSENCE_RULE = (
    "A blocker marked 'based on absence of <record>' rests on a record that is not in the feed, "
    "not on a positive fact (ADR-034)."
)


class TimelineError(ValueError):
    """The records could not be read (unknown container, tool error, wrong container)."""


@dataclass(frozen=True)
class Ref:
    tool: str
    source_system: str
    source_id: str

    def text(self) -> str:
        return f"{self.source_system}:{self.source_id}"


@dataclass(frozen=True)
class Records:
    shipment: S.Shipment
    holds: list[S.Hold]
    availability: list[S.Availability]
    appointments: list[S.AppointmentEvent]
    gates: list[S.GateTransaction]

    def to_dict(self) -> dict:
        """Plain JSON data, so the records can pass between workflow activities."""
        return {
            "shipment": self.shipment.model_dump(mode="json"),
            "holds": [x.model_dump(mode="json") for x in self.holds],
            "availability": [x.model_dump(mode="json") for x in self.availability],
            "appointments": [x.model_dump(mode="json") for x in self.appointments],
            "gates": [x.model_dump(mode="json") for x in self.gates],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Records":
        """Validates again: the same strict models as the tools use."""
        return cls(
            S.Shipment.model_validate(data["shipment"]),
            [S.Hold.model_validate(x) for x in data["holds"]],
            [S.Availability.model_validate(x) for x in data["availability"]],
            [S.AppointmentEvent.model_validate(x) for x in data["appointments"]],
            [S.GateTransaction.model_validate(x) for x in data["gates"]],
        )


@dataclass(frozen=True)
class TimelineEvent:
    utc: datetime
    local: datetime  # in the event's own IANA zone
    time_zone: str
    terminal_date: date  # the date in the shipment's terminal zone
    kind: str
    record_kind: str
    status: str  # confirmed (ACTUAL) or reported (PLANNED, ESTIMATED)
    ref: Ref


@dataclass(frozen=True)
class Fact:
    text: str
    refs: list[Ref]


@dataclass(frozen=True)
class Conflict:
    reason: str
    refs: list[Ref]


@dataclass(frozen=True)
class Alternative:
    type: str
    would_confirm: str
    would_rule_out: str


@dataclass(frozen=True)
class BlockerUse:
    type: str
    basis: str  # "record" or "absence"
    absent: Optional[str]
    refs: list[Ref]
    citations: list[str]


@dataclass(frozen=True)
class Period:
    start: date
    end: date
    verdict: str  # confirmed_blocker, likely_blocker, multiple_blockers, evidence_conflicting, ...
    blockers: list[BlockerUse]
    alternatives: list[Alternative]
    statement: str


@dataclass(frozen=True)
class Overall:
    kind: str  # confirmed, unknown, no_delay
    type: Optional[str]
    reason: str
    refs: list[Ref]
    escalate: bool


@dataclass(frozen=True)
class DelayAnalysis:
    container_no: str
    terminal_tz: str
    timeline: list[TimelineEvent]
    facts: list[Fact]
    assumptions: list[str]
    conflicts: list[Conflict]
    periods: list[Period]
    overall: Overall
    pickup: Optional[date] = None

    def to_dict(self) -> dict:
        return _plain(self)


def _plain(x: Any) -> Any:
    if hasattr(x, "__dataclass_fields__"):
        return {k: _plain(getattr(x, k)) for k in x.__dataclass_fields__}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    if isinstance(x, (date, datetime)):
        return x.isoformat()
    if isinstance(x, Enum):
        return x.value
    return x


# ------------------------------------------------------------------ reading the tools


async def _call(client: Client, tool: str, args: dict, model: type[S.Strict]) -> Any:
    res = await client.call_tool(tool, args)
    if res.is_error:
        text = " ".join(getattr(c, "text", "") for c in res.content)
        raise TimelineError(f"{tool} failed: {text.strip() or 'tool error'}")
    return model.model_validate(res.structured_content)


async def fetch(
    tms: Any, terminal: Any, container_no: str, tracer: Optional[Tracer] = None
) -> Records:
    """Read one container's records through the five M13.1 read tools, and nothing else.
    With a tracer each read is a `tool` span holding the server, tool and container id, never
    the result (ADR-043)."""
    args = {"container_no": container_no}
    failure: Optional[TimelineError] = None

    async def read(client: Client, server: str, tool: str, model: type[S.Strict]) -> Any:
        if tracer is None:
            return await _call(client, tool, args, model)
        with tracer.span(tool, "tool", server=server, container_no=container_no):
            return await _call(client, tool, args, model)

    async with Client(tms) as t, Client(terminal) as x:
        try:  # raise only after the clients closed: inside, the error arrives in a task group
            ship = (await read(t, "tms", "get_shipment", S.ShipmentOut)).shipment
            holds = await read(x, "terminal", "get_holds", S.HoldsOut)
            avail = await read(x, "terminal", "get_availability", S.AvailabilityOut)
            appts = await read(x, "terminal", "get_appointments", S.AppointmentsOut)
            gates = await read(x, "terminal", "get_gate_transactions", S.GateTransactionsOut)
        except TimelineError as e:
            failure = e
    if failure is not None:
        raise failure
    for out in (holds, avail, appts, gates):
        if out.container_no != container_no:
            raise TimelineError(f"tool returned {out.container_no}, asked for {container_no}")
    return Records(ship, holds.holds, avail.availability, appts.appointments, gates.transactions)


# ------------------------------------------------------------------ the timeline


def _ref(tool: str, e: S.EventMeta) -> Ref:
    return Ref(tool, e.source_system, e.source_id)


def _described(rec: Records) -> list[tuple[str, str, S.EventMeta]]:
    out: list[tuple[str, str, S.EventMeta]] = []
    out += [("get_holds", f"HOLD {h.hold_type.value} {h.action.value}", h) for h in rec.holds]
    out += [("get_availability", f"AVAILABILITY {a.status.value}", a) for a in rec.availability]
    out += [
        ("get_appointments", f"APPOINTMENT {a.event.value} {a.appointment_id}", a)
        for a in rec.appointments
    ]
    out += [("get_gate_transactions", f"GATE {g.event.value}", g) for g in rec.gates]
    return out


def build_timeline(rec: Records) -> list[TimelineEvent]:
    terminal = ZoneInfo(rec.shipment.terminal_tz)
    events = [
        TimelineEvent(
            utc=e.event_time.astimezone(ZoneInfo("UTC")),
            local=e.event_time.astimezone(ZoneInfo(e.time_zone)),
            time_zone=e.time_zone,
            terminal_date=e.event_time.astimezone(terminal).date(),
            kind=kind,
            record_kind=e.record_kind.value,
            status="confirmed" if e.record_kind is S.RecordKind.ACTUAL else "reported",
            ref=_ref(tool, e),
        )
        for tool, kind, e in _described(rec)
    ]
    return sorted(events, key=lambda v: (v.utc, v.ref.source_system, v.ref.source_id))


# ------------------------------------------------------------------ blockers


@dataclass(frozen=True)
class _Blocker:
    type: str
    start: datetime
    end: Optional[datetime]  # None: still open in the feed
    basis: str
    absent: Optional[str]
    refs: tuple[Ref, ...]


def _actual(items: list) -> list:
    return sorted(
        (i for i in items if i.record_kind is S.RecordKind.ACTUAL),
        key=lambda i: (i.event_time, i.source_id),
    )


def _open_close(
    events: list,
    is_open,
    is_close,
    type_: str,
    tool: str,
    closes_name: str,
    conflicts: list[Conflict],
    close_needs_open: bool,
) -> list[_Blocker]:
    out: list[_Blocker] = []
    opened = None
    for e in events:
        if is_open(e):
            opened = opened or e
        elif is_close(e):
            if opened is None:
                if close_needs_open:
                    conflicts.append(
                        Conflict(
                            f"{type_} {closes_name} {e.source_id} has no earlier record that "
                            "placed it",
                            [_ref(tool, e)],
                        )
                    )
                continue
            out.append(
                _Blocker(
                    type_,
                    opened.event_time,
                    e.event_time,
                    "record",
                    None,
                    (_ref(tool, opened), _ref(tool, e)),
                )
            )
            opened = None
    if opened is not None:
        out.append(
            _Blocker(
                type_,
                opened.event_time,
                None,
                "absence",
                f"{closes_name} for {opened.source_id}",
                (_ref(tool, opened),),
            )
        )
    return out


def _blockers(rec: Records, tz: ZoneInfo, conflicts: list[Conflict]) -> list[_Blocker]:
    out: list[_Blocker] = []
    holds = _actual(rec.holds)
    for t in S.HoldType:
        out += _open_close(
            [h for h in holds if h.hold_type is t],
            lambda h: h.action is S.HoldAction.PLACED,
            lambda h: h.action is S.HoldAction.RELEASED,
            t.value,
            "get_holds",
            "RELEASED",
            conflicts,
            True,
        )
    out += _open_close(
        _actual(rec.availability),
        lambda a: a.status is S.AvailabilityStatus.NOT_AVAILABLE,
        lambda a: a.status is S.AvailabilityStatus.AVAILABLE,
        "TERMINAL_NOT_AVAILABLE",
        "get_availability",
        "AVAILABLE",
        conflicts,
        False,
    )
    # a request with no offer yet; an OFFERED or CANCELLED record only ends the claim
    appts = sorted(rec.appointments, key=lambda a: (a.event_time, a.source_id))
    for req in _actual([a for a in appts if a.event is S.AppointmentKind.REQUESTED]):
        ender = next(
            (
                a
                for a in appts
                if a.appointment_id == req.appointment_id
                and a.event in (S.AppointmentKind.OFFERED, S.AppointmentKind.CANCELLED)
                and a.event_time >= req.event_time
            ),
            None,
        )
        refs = (_ref("get_appointments", req),) + (
            (_ref("get_appointments", ender),) if ender else ()
        )
        out.append(
            _Blocker(
                "APPOINTMENT",
                req.event_time,
                ender.event_time if ender else None,
                "absence",
                f"OFFERED for {req.appointment_id}",
                refs,
            )
        )
    # a truck gate-in with no gate-out the same terminal-local day
    gates = _actual(rec.gates)
    outs = [g for g in gates if g.event is S.GateEvent.GATE_OUT]
    for gi in [g for g in gates if g.event is S.GateEvent.TRUCK_GATE_IN]:
        day = gi.event_time.astimezone(tz).date()
        go = next((g for g in outs if g.event_time >= gi.event_time), None)
        if go is not None and go.event_time.astimezone(tz).date() == day:
            continue
        refs = (_ref("get_gate_transactions", gi),) + (
            (_ref("get_gate_transactions", go),) if go else ()
        )
        out.append(
            _Blocker(
                "TERMINAL_GATE",
                gi.event_time,
                go.event_time if go else None,
                "absence",
                f"GATE_OUT on {day.isoformat()}",
                refs,
            )
        )
    return out


def _conflicts(
    rec: Records, tz: ZoneInfo, blockers: list[_Blocker], conflicts: list[Conflict]
) -> None:
    for tool, kind, e in _described(rec):
        if e.record_kind is not S.RecordKind.ACTUAL:
            continue
        zone_offset = e.event_time.astimezone(ZoneInfo(e.time_zone)).utcoffset()
        if e.event_time.utcoffset() != zone_offset:
            conflicts.append(
                Conflict(
                    f"{kind}: UTC offset {_offset(e.event_time.utcoffset())} does not match "
                    f"{e.time_zone} at that time ({_offset(zone_offset)})",
                    [_ref(tool, e)],
                )
            )
    gates = _actual(rec.gates)
    outs = [g for g in gates if g.event is S.GateEvent.GATE_OUT]
    for g in gates:
        if g.event_time.astimezone(tz).date() < rec.shipment.discharged_on:
            conflicts.append(
                Conflict(
                    f"{g.event.value} {g.source_id} is before discharge on "
                    f"{rec.shipment.discharged_on.isoformat()}",
                    [_ref("get_gate_transactions", g)],
                )
            )
    first_out = outs[0] if outs else None
    if first_out is not None:
        for gi in [g for g in gates if g.event is S.GateEvent.TRUCK_GATE_IN]:
            if gi.event_time > first_out.event_time:
                conflicts.append(
                    Conflict(
                        f"TRUCK_GATE_IN {gi.source_id} after GATE_OUT {first_out.source_id}",
                        [
                            _ref("get_gate_transactions", gi),
                            _ref("get_gate_transactions", first_out),
                        ],
                    )
                )
        for b in blockers:
            if (
                b.type in HOLD_TYPES + ("TERMINAL_NOT_AVAILABLE",)
                and b.start < first_out.event_time
            ):
                if b.end is None or b.end > first_out.event_time:
                    conflicts.append(
                        Conflict(
                            f"{b.type} still active at GATE_OUT {first_out.source_id}",
                            list(b.refs) + [_ref("get_gate_transactions", first_out)],
                        )
                    )
    booked = {
        (a.appointment_id, a.event_time)
        for a in rec.appointments
        if a.event is S.AppointmentKind.BOOKED
    }
    for m in _actual([a for a in rec.appointments if a.event is S.AppointmentKind.MISSED]):
        if not any(i == m.appointment_id and t <= m.event_time for i, t in booked):
            conflicts.append(
                Conflict(
                    f"MISSED {m.appointment_id} has no earlier BOOKED record",
                    [_ref("get_appointments", m)],
                )
            )


def _offset(delta: Optional[timedelta]) -> str:
    if delta is None:
        return "none"
    minutes = int(delta.total_seconds() // 60)
    sign = "-" if minutes < 0 else "+"
    return f"{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


# ------------------------------------------------------------------ the analysis


_HOLD_CONFIRM = "an ACTUAL {t} hold PLACED record with no RELEASED record before the day"
_HOLD_RULE_OUT = "an ACTUAL {t} hold RELEASED record before the day, or no PLACED record"
_ALTERNATIVES = {
    "TERMINAL_NOT_AVAILABLE": (
        "an ACTUAL NOT_AVAILABLE availability record with no later AVAILABLE record",
        "an ACTUAL AVAILABLE availability record before the day",
    ),
    "APPOINTMENT": (
        "an ACTUAL appointment REQUESTED record with no OFFERED record yet",
        "an OFFERED or CANCELLED record for the request before the day",
    ),
    "TERMINAL_GATE": (
        "an ACTUAL TRUCK_GATE_IN record with no GATE_OUT record on that local day",
        "a GATE_OUT record on the local day of the gate-in, or no TRUCK_GATE_IN record",
    ),
}


def _alternative(type_: str) -> Alternative:
    if type_ in HOLD_TYPES:
        return Alternative(type_, _HOLD_CONFIRM.format(t=type_), _HOLD_RULE_OUT.format(t=type_))
    return Alternative(type_, *_ALTERNATIVES[type_])


def _day_bounds(d: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    return (
        datetime.combine(d, time.min, tzinfo=tz),
        datetime.combine(d + timedelta(days=1), time.min, tzinfo=tz),
    )


def _mark(text: str, absent: Optional[str]) -> str:
    return f"{text} [based on absence of {absent}]" if absent else text


def _uses(active: list[_Blocker]) -> list[BlockerUse]:
    uses = []
    for t in BLOCKER_TYPES:
        mine = [b for b in active if b.type == t]
        if not mine:
            continue
        refs = list(dict.fromkeys(r for b in mine for r in b.refs))
        absence = [b for b in mine if b.basis == "absence"]
        absent = "; ".join(dict.fromkeys(b.absent for b in absence if b.absent)) or None
        citations = []
        for r in refs:
            owners = [b for b in mine if r in b.refs]
            marks = [b.absent for b in owners if b.basis == "absence" and b.refs[0] == r]
            citations.append(_mark(f"{r.text()} ({r.tool})", marks[0] if marks else None))
        uses.append(BlockerUse(t, "absence" if absence else "record", absent, refs, citations))
    return uses


def _statement(verdict: str, uses: list[BlockerUse]) -> str:
    if verdict == "cause_not_established":
        return "Cause not established: no ACTUAL record shows a blocker on these days"
    parts = [_mark(u.type, u.absent) for u in uses]
    if verdict == "confirmed_blocker":
        return f"Confirmed blocker {parts[0]}"
    if verdict == "likely_blocker":
        u = uses[0]
        return f"Likely {u.type} (based on absence of {u.absent})"
    return "Multiple blockers: " + ", ".join(parts)


def _unknown(rec: Records, timeline, facts, conflicts, reason, refs, pickup=None) -> DelayAnalysis:
    return DelayAnalysis(
        rec.shipment.container_no,
        rec.shipment.terminal_tz,
        timeline,
        facts,
        [DAY_RULE, ABSENCE_RULE],
        conflicts,
        [],
        Overall("unknown", None, reason, refs, True),
        pickup,
    )


def analyse(rec: Records, rule: FreeTimeRule, as_of: date) -> DelayAnalysis:
    tz = ZoneInfo(rec.shipment.terminal_tz)
    timeline = build_timeline(rec)
    facts = [
        Fact(
            f"Appointment {m.appointment_id} was missed (slot "
            f"{m.slot_start.astimezone(tz).isoformat() if m.slot_start else 'not given'})",
            [_ref("get_appointments", m)],
        )
        for m in _actual([a for a in rec.appointments if a.event is S.AppointmentKind.MISSED])
    ]
    conflicts: list[Conflict] = []
    blockers = _blockers(rec, tz, conflicts)
    _conflicts(rec, tz, blockers, conflicts)

    gate_outs = [g for g in _actual(rec.gates) if g.event is S.GateEvent.GATE_OUT]
    try:
        pickup = picked_up_on(
            [
                {
                    "event": "GATE_OUT",
                    "occurred_at": g.event_time.isoformat(),
                    "source_msg_id": g.source_id,
                }
                for g in gate_outs
            ],
            rec.shipment.terminal_tz,
        )
    except PickupError as e:
        return _unknown(
            rec,
            timeline,
            facts,
            conflicts,
            f"pickup not established: {e}",
            [_ref("get_gate_transactions", g) for g in gate_outs],
        )
    if pickup is not None:
        facts.append(
            Fact(
                f"Container left the terminal on {pickup.isoformat()} (terminal-local date of "
                "GATE_OUT)",
                [_ref("get_gate_transactions", g) for g in gate_outs],
            )
        )
    try:
        charged = demurrage(rule, rec.shipment.discharged_on, as_of, pickup)
    except ValueError as e:
        return _unknown(
            rec, timeline, facts, conflicts, f"free-time terms unusable: {e}", [], pickup
        )
    days = [d for d, _ in charged.breakdown]  # dates only: the amounts are never read here

    conflict_refs = list(dict.fromkeys(r for c in conflicts for r in c.refs))
    if conflicts:
        reason = "evidence conflicting: " + "; ".join(c.reason for c in conflicts)
    if not days:
        if conflicts:
            return DelayAnalysis(
                rec.shipment.container_no,
                rec.shipment.terminal_tz,
                timeline,
                facts,
                [DAY_RULE, ABSENCE_RULE],
                conflicts,
                [],
                Overall("unknown", None, reason, conflict_refs, True),
                pickup,
            )
        return DelayAnalysis(
            rec.shipment.container_no,
            rec.shipment.terminal_tz,
            timeline,
            facts,
            [DAY_RULE, ABSENCE_RULE],
            conflicts,
            [],
            Overall("no_delay", None, "no chargeable day up to the as-of date", [], False),
            pickup,
        )

    daily: list[tuple[date, str, list[BlockerUse]]] = []
    for d in days:
        if conflicts:
            daily.append((d, "evidence_conflicting", []))
            continue
        start, end = _day_bounds(d, tz)
        active = [b for b in blockers if b.start < end and (b.end is None or b.end > start)]
        uses = _uses(active)
        verdict = (
            "cause_not_established"
            if not uses
            else ("confirmed_blocker" if uses[0].basis == "record" else "likely_blocker")
            if len(uses) == 1
            else "multiple_blockers"
        )
        daily.append((d, verdict, uses))

    def key(item):
        _, verdict, uses = item
        return verdict, tuple((u.type, u.basis, tuple(u.refs)) for u in uses)

    periods: list[Period] = []
    for item in daily:
        d, verdict, uses = item
        if (
            periods
            and key(item) == key((None, periods[-1].verdict, periods[-1].blockers))
            and (periods[-1].end + timedelta(days=1) == d)
        ):
            last = periods[-1]
            periods[-1] = Period(
                last.start, d, last.verdict, last.blockers, last.alternatives, last.statement
            )
            continue
        alts = (
            []
            if verdict == "evidence_conflicting"
            else [_alternative(t) for t in BLOCKER_TYPES if t not in {u.type for u in uses}]
        )
        statement = (
            "Evidence conflicting: " + "; ".join(c.reason for c in conflicts)
            if verdict == "evidence_conflicting"
            else _statement(verdict, uses)
        )
        periods.append(Period(d, d, verdict, uses, alts, statement))

    return DelayAnalysis(
        rec.shipment.container_no,
        rec.shipment.terminal_tz,
        timeline,
        facts,
        [DAY_RULE, ABSENCE_RULE],
        conflicts,
        periods,
        _overall(periods, conflicts, conflict_refs),
        pickup,
    )


def _overall(periods: list[Period], conflicts: list[Conflict], conflict_refs: list[Ref]) -> Overall:
    if conflicts:
        reason = "evidence conflicting: " + "; ".join(c.reason for c in conflicts)
        return Overall("unknown", None, reason, conflict_refs, True)
    types = {tuple(u.type for u in p.blockers) for p in periods}
    single = all(p.verdict in ("confirmed_blocker", "likely_blocker") for p in periods)
    if single and len(types) == 1:
        type_ = periods[0].blockers[0].type
        refs = list(dict.fromkeys(r for p in periods for r in p.blockers[0].refs))
        absent = list(dict.fromkeys(p.blockers[0].absent for p in periods if p.blockers[0].absent))
        if not absent:  # every period rests on positive records
            reason = f"every chargeable day is covered by a confirmed {type_} blocker"
            return Overall("confirmed", type_, reason, refs, False)
        reason = (
            f"every chargeable day is covered by a {type_} blocker, but part of it is based "
            f"on absence of {'; '.join(absent)}"
        )
        return Overall("likely", type_, reason, refs, False)
    if any(p.verdict == "cause_not_established" for p in periods):
        p = next(p for p in periods if p.verdict == "cause_not_established")
        reason = f"cause not established for {p.start.isoformat()} to {p.end.isoformat()}"
    elif any(p.verdict == "multiple_blockers" for p in periods):
        p = next(p for p in periods if p.verdict == "multiple_blockers")
        reason = f"multiple blockers for {p.start.isoformat()} to {p.end.isoformat()}"
    else:
        reason = "the confirmed blocker differs between periods"
    return Overall("unknown", None, reason, [], True)
