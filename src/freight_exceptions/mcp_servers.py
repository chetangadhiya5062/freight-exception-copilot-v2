"""Read-only mock MCP servers for the TMS and the terminal (M13.1, ADR-032).

Built on the official MCP Python SDK. Both servers load a small synthetic fixture when they are
created and validate every record against `mcp_schemas`, so a bad record fails loudly there and
never at call time. Every tool is labelled risk "read". Data returned by a tool is data, never
instructions (rule 7): nothing in a record changes the tool set. Writes belong to M13.2."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from freight_exceptions import mcp_schemas as S

READ_ANNOTATIONS = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
READ_META = {"risk": "read"}


def _load(folder: Path, name: str) -> dict:
    return json.loads((Path(folder) / name).read_text(encoding="utf-8"))


def _events(data: dict, key: str, model: type[S.EventMeta], known: set[str]) -> list:
    records = [model.model_validate(r) for r in data.get(key, [])]
    for r in records:
        if r.container_no not in known:
            raise ValueError(f"{key} {r.source_id}: unknown container {r.container_no}")
    return sorted(records, key=lambda r: (r.event_time, r.source_id))


def tms_server(folder: Path) -> MCPServer:
    data = _load(folder, "tms.json")
    shipments = [S.Shipment.model_validate(s) for s in data["shipments"]]
    documents = [S.DocumentRef.model_validate(d) for d in data.get("documents", [])]
    ids = {s.shipment_id for s in shipments}
    for d in documents:
        if d.shipment_id not in ids:
            raise ValueError(f"document {d.doc_ref}: unknown shipment {d.shipment_id}")

    server = MCPServer("example-tms")

    @server.tool(annotations=READ_ANNOTATIONS, meta=READ_META)
    def get_shipment(container_no: str) -> S.ShipmentOut:
        """Read one shipment by container number. Risk: read."""
        for s in shipments:
            if s.container_no == container_no:
                return S.ShipmentOut(shipment=s)
        raise ValueError(f"unknown container {container_no}")

    @server.tool(annotations=READ_ANNOTATIONS, meta=READ_META)
    def list_documents(shipment_id: str) -> S.DocumentsOut:
        """List the document references of one shipment. Risk: read."""
        if shipment_id not in ids:
            raise ValueError(f"unknown shipment {shipment_id}")
        return S.DocumentsOut(
            shipment_id=shipment_id,
            documents=[d for d in documents if d.shipment_id == shipment_id],
        )

    return server


def terminal_server(folder: Path) -> MCPServer:
    data = _load(folder, "terminal.json")
    known = set(data["containers"])
    holds = _events(data, "holds", S.Hold, known)
    availability = _events(data, "availability", S.Availability, known)
    appointments = _events(data, "appointments", S.AppointmentEvent, known)
    gates = _events(data, "gate_transactions", S.GateTransaction, known)

    def check(container_no: str) -> None:
        if container_no not in known:
            raise ValueError(f"unknown container {container_no}")

    server = MCPServer("example-terminal")

    @server.tool(annotations=READ_ANNOTATIONS, meta=READ_META)
    def get_holds(container_no: str, hold_type: Optional[S.HoldType] = None) -> S.HoldsOut:
        """Holds placed and released on a container, optionally of one type. Risk: read."""
        check(container_no)
        return S.HoldsOut(
            container_no=container_no,
            holds=[
                h
                for h in holds
                if h.container_no == container_no and hold_type in (None, h.hold_type)
            ],
        )

    @server.tool(annotations=READ_ANNOTATIONS, meta=READ_META)
    def get_availability(container_no: str) -> S.AvailabilityOut:
        """Availability reports for a container: observed status and estimates. Risk: read."""
        check(container_no)
        return S.AvailabilityOut(
            container_no=container_no,
            availability=[a for a in availability if a.container_no == container_no],
        )

    @server.tool(annotations=READ_ANNOTATIONS, meta=READ_META)
    def get_appointments(container_no: str) -> S.AppointmentsOut:
        """Appointment history: requested, offered, booked, cancelled, missed. Risk: read."""
        check(container_no)
        return S.AppointmentsOut(
            container_no=container_no,
            appointments=[a for a in appointments if a.container_no == container_no],
        )

    @server.tool(annotations=READ_ANNOTATIONS, meta=READ_META)
    def get_gate_transactions(container_no: str) -> S.GateTransactionsOut:
        """Truck gate-in and container gate-out transactions. Risk: read."""
        check(container_no)
        return S.GateTransactionsOut(
            container_no=container_no,
            transactions=[g for g in gates if g.container_no == container_no],
        )

    return server
