"""Typed records returned by the read-only TMS and terminal MCP tools (M13.1, ADR-032).

Every event carries its event time with a UTC offset, the terminal time zone, the source system,
the source id and a record kind. Nothing is defaulted or guessed (ADR-029): a naive time, a
missing or unknown zone, or a missing or unknown record kind fails validation."""

from __future__ import annotations

from datetime import date
from enum import Enum
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

CONTAINER_PATTERN = r"^[A-Z]{4}[0-9]{7}$"


def check_time_zone(name: str) -> str:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"unknown time zone {name!r}") from None
    return name


class RecordKind(str, Enum):
    ACTUAL = "ACTUAL"
    PLANNED = "PLANNED"
    ESTIMATED = "ESTIMATED"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EventMeta(Strict):
    container_no: str = Field(pattern=CONTAINER_PATTERN)
    event_time: AwareDatetime
    time_zone: str
    source_system: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    record_kind: RecordKind

    _zone = field_validator("time_zone")(check_time_zone)

    def _expect_kind(self, *allowed: RecordKind) -> None:
        if self.record_kind not in allowed:
            raise ValueError(
                f"{type(self).__name__} {self.source_id}: record_kind {self.record_kind.value} "
                f"not allowed here, expected {' or '.join(k.value for k in allowed)}"
            )


class HoldType(str, Enum):
    CUSTOMS = "CUSTOMS"
    FREIGHT = "FREIGHT"
    TERMINAL = "TERMINAL"
    OTHER_AGENCY = "OTHER_AGENCY"


class HoldAction(str, Enum):
    PLACED = "PLACED"
    RELEASED = "RELEASED"


class Hold(EventMeta):
    hold_type: HoldType
    action: HoldAction
    detail: Optional[str] = None

    @model_validator(mode="after")
    def _kind(self) -> "Hold":
        self._expect_kind(RecordKind.ACTUAL)
        return self


class AvailabilityStatus(str, Enum):
    AVAILABLE = "AVAILABLE"
    NOT_AVAILABLE = "NOT_AVAILABLE"
    ESTIMATED_AVAILABLE = "ESTIMATED_AVAILABLE"


class Availability(EventMeta):
    status: AvailabilityStatus
    estimated_available_at: Optional[AwareDatetime] = None
    detail: Optional[str] = None

    @model_validator(mode="after")
    def _kind(self) -> "Availability":
        if self.status is AvailabilityStatus.ESTIMATED_AVAILABLE:
            self._expect_kind(RecordKind.ESTIMATED)
            if self.estimated_available_at is None:
                raise ValueError(f"{self.source_id}: an estimate needs estimated_available_at")
        else:
            self._expect_kind(RecordKind.ACTUAL)
            if self.estimated_available_at is not None:
                raise ValueError(f"{self.source_id}: estimated_available_at only on an estimate")
        return self


class AppointmentKind(str, Enum):
    REQUESTED = "REQUESTED"
    OFFERED = "OFFERED"
    BOOKED = "BOOKED"
    CANCELLED = "CANCELLED"
    MISSED = "MISSED"


PLANNED_APPOINTMENTS = {AppointmentKind.OFFERED, AppointmentKind.BOOKED}


class AppointmentEvent(EventMeta):
    appointment_id: str = Field(min_length=1)
    event: AppointmentKind
    slot_start: Optional[AwareDatetime] = None
    detail: Optional[str] = None

    @model_validator(mode="after")
    def _kind(self) -> "AppointmentEvent":
        if self.event in PLANNED_APPOINTMENTS:
            self._expect_kind(RecordKind.PLANNED)
        else:
            self._expect_kind(RecordKind.ACTUAL)
        return self


class GateEvent(str, Enum):
    TRUCK_GATE_IN = "TRUCK_GATE_IN"
    GATE_OUT = "GATE_OUT"  # the name workflow.picked_up_on reads


class GateTransaction(EventMeta):
    event: GateEvent
    detail: Optional[str] = None

    @model_validator(mode="after")
    def _kind(self) -> "GateTransaction":
        self._expect_kind(RecordKind.ACTUAL)
        return self


class Shipment(Strict):
    shipment_id: str = Field(min_length=1)
    container_no: str = Field(pattern=CONTAINER_PATTERN)
    house_bl: str
    master_bl: str
    terminal: str
    terminal_tz: str
    port_of_discharge: str
    discharged_on: date
    source_system: str = Field(min_length=1)
    source_id: str = Field(min_length=1)

    _zone = field_validator("terminal_tz")(check_time_zone)


class DocumentRef(Strict):
    doc_ref: str = Field(min_length=1)
    shipment_id: str = Field(min_length=1)
    doc_type: str = Field(min_length=1)
    source_system: str = Field(min_length=1)
    source_id: str = Field(min_length=1)


class ShipmentOut(Strict):
    shipment: Shipment


class DocumentsOut(Strict):
    shipment_id: str
    documents: list[DocumentRef]


class HoldsOut(Strict):
    container_no: str
    holds: list[Hold]


class AvailabilityOut(Strict):
    container_no: str
    availability: list[Availability]


class AppointmentsOut(Strict):
    container_no: str
    appointments: list[AppointmentEvent]


class GateTransactionsOut(Strict):
    container_no: str
    transactions: list[GateTransaction]


class WriteOut(Strict):
    """Result of an approved write. `replayed` is true when the same idem_key came back and the
    stored result was returned without a second write."""

    tool: str
    status: str
    ref: str
    idem_key: str
    approval_id: int
    replayed: bool


class UpdateErpStatus(Strict):
    """Exactly the payload of the `update_erp_status` proposal action (ADR-038)."""

    container_no: str
    status: str
    free_time_ended: str


class CorrectEntryClassification(Strict):
    entry_no: str
    line: int = Field(strict=True)
    from_hts: str
    to_hts: str
    mechanism: str


class RequestBlCorrection(Strict):
    bl_number: str
    field: str
    current: Optional[str]
    requested: Optional[str]


class SendDdDispute(Strict):
    invoice_id: str
    defects: list[str]
    dispute_by: Optional[str]
