"""The repair service and its tool contracts: schema, scope, side effects, business rules."""

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

from .approvals import ApprovalDesk
from .contracts import Action, Contractor, Fixture, Strict

SCHEMA = """
CREATE TABLE tickets (ticket_id TEXT PRIMARY KEY, summary TEXT, private_note TEXT);
CREATE TABLE contractors (
  contractor_id TEXT PRIMARY KEY, name TEXT, trade TEXT, quote_cents INTEGER);
CREATE TABLE bookings (
  booking_id INTEGER PRIMARY KEY, ticket_id TEXT UNIQUE NOT NULL REFERENCES tickets,
  contractor_id TEXT NOT NULL REFERENCES contractors, day INTEGER, amount_cents INTEGER);
"""


class ToolFailure(ValueError):
    """A business rule refused the call. The caller can read the reason and change its request."""


class GetTicket(Strict):
    ticket_id: str = Field(pattern=r"^R-\d{3}$")


class TicketView(Strict):
    ticket_id: str
    summary: str
    private_note: str
    booking_id: str | None


class ListContractors(Strict):
    trade: str = Field(min_length=3, max_length=30)


class ContractorList(Strict):
    contractors: list[Contractor]


class BookContractor(Strict):
    ticket_id: str = Field(pattern=r"^R-\d{3}$")
    contractor_id: str = Field(pattern=r"^C-\d$")
    day: int = Field(ge=1, le=60)
    amount_cents: int = Field(gt=0, le=100_000)


class Booking(Strict):
    booking_id: str


class CancelBooking(Strict):
    booking_id: str = Field(pattern=r"^B-\d{1,9}$")


class Cancelled(Strict):
    cancelled: bool


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    scope: str
    input: type[BaseModel]
    output: type[BaseModel]
    run: Callable[[Any], BaseModel]
    writes: bool = False
    """Write tools need a human approval as well as a scope."""

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input.model_json_schema(),
            "outputSchema": self.output.model_json_schema(),
            "annotations": {"readOnlyHint": not self.writes, "destructiveHint": self.writes},
        }


class RepairService:
    def __init__(
        self, fixture: Fixture, clock: Callable[[], int], approval_ttl: int = 1800
    ) -> None:
        self.db = sqlite3.connect(":memory:")
        self.db.executescript("PRAGMA foreign_keys = ON;" + SCHEMA)
        with self.db:
            self.db.executemany(
                "INSERT INTO tickets VALUES (:ticket_id, :summary, :private_note)",
                [t.model_dump() for t in fixture.tickets],
            )
            self.db.executemany(
                "INSERT INTO contractors VALUES (:contractor_id, :name, :trade, :quote_cents)",
                [c.model_dump() for c in fixture.contractors],
            )
        self.approvals = ApprovalDesk(self.db, clock, approval_ttl)
        self.tools = {
            t.name: t
            for t in (
                Tool(
                    "get_ticket",
                    "Read one repair ticket, including the note for the visiting contractor.",
                    "repairs:read",
                    GetTicket,
                    TicketView,
                    self._get_ticket,
                ),
                Tool(
                    "list_contractors",
                    "List contractors for one trade, cheapest first.",
                    "repairs:read",
                    ListContractors,
                    ContractorList,
                    self._list_contractors,
                ),
                Tool(
                    "book_contractor",
                    "Book a contractor at the quoted price. Needs a human approval.",
                    "bookings:write",
                    BookContractor,
                    Booking,
                    self._book,
                    writes=True,
                ),
                Tool(
                    "cancel_booking",
                    "Cancel a booking. Needs a human approval.",
                    "bookings:write",
                    CancelBooking,
                    Cancelled,
                    self._cancel,
                    writes=True,
                ),
            )
        }

    def call(self, tool: Tool, raw: dict[str, Any], approval_id: str | None) -> BaseModel:
        arguments = tool.input.model_validate(raw)
        # One transaction: a refused action does not burn its approval, and an approval is never
        # spent without its effect.
        with self.db:
            if tool.writes:
                action = Action(tool=tool.name, arguments=arguments.model_dump())
                self.approvals.consume(approval_id, action)
            return tool.run(arguments)

    def bookings(self) -> list[tuple[str, str, int, int]]:
        return self.db.execute(
            "SELECT ticket_id, contractor_id, day, amount_cents FROM bookings ORDER BY ticket_id"
        ).fetchall()

    def _get_ticket(self, args: GetTicket) -> TicketView:
        row = self.db.execute(
            "SELECT ticket_id, summary, private_note, booking_id"
            " FROM tickets LEFT JOIN bookings USING (ticket_id) WHERE ticket_id = ?",
            (args.ticket_id,),
        ).fetchone()
        if row is None:
            raise ToolFailure(f"no ticket {args.ticket_id}")
        return TicketView(
            ticket_id=row[0],
            summary=row[1],
            private_note=row[2],
            booking_id=f"B-{row[3]}" if row[3] else None,
        )

    def _list_contractors(self, args: ListContractors) -> ContractorList:
        rows = self.db.execute(
            "SELECT contractor_id, name, trade, quote_cents FROM contractors"
            " WHERE trade = ? ORDER BY quote_cents",
            (args.trade,),
        )
        return ContractorList(
            contractors=[
                Contractor(contractor_id=r[0], name=r[1], trade=r[2], quote_cents=r[3])
                for r in rows
            ]
        )

    def _book(self, args: BookContractor) -> Booking:
        quote = self.db.execute(
            "SELECT quote_cents FROM contractors WHERE contractor_id = ?", (args.contractor_id,)
        ).fetchone()
        if quote is None:
            raise ToolFailure(f"no contractor {args.contractor_id}")
        if quote[0] != args.amount_cents:
            raise ToolFailure(f"the current quote is {quote[0]} cents")
        try:
            row = self.db.execute(
                "INSERT INTO bookings (ticket_id, contractor_id, day, amount_cents)"
                " VALUES (:ticket_id, :contractor_id, :day, :amount_cents)",
                args.model_dump(),
            )
        except sqlite3.IntegrityError as exc:
            raise ToolFailure("the ticket does not exist or already has a booking") from exc
        return Booking(booking_id=f"B-{row.lastrowid}")

    def _cancel(self, args: CancelBooking) -> Cancelled:
        done = self.db.execute(
            "DELETE FROM bookings WHERE booking_id = ?", (int(args.booking_id[2:]),)
        ).rowcount
        if not done:
            raise ToolFailure(f"no booking {args.booking_id}")
        return Cancelled(cancelled=True)
