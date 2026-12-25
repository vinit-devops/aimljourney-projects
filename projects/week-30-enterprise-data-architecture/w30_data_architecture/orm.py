"""The same page of tickets loaded three ways, with the queries counted."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import ForeignKey, create_engine, event, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    joinedload,
    mapped_column,
    raiseload,
    relationship,
    selectinload,
)


class Base(DeclarativeBase):
    pass


class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]


class Comment(Base):
    __tablename__ = "comments"
    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"))
    body: Mapped[str]


class Ticket(Base):
    __tablename__ = "tickets"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant: Mapped[str]
    subject: Mapped[str]
    created_day: Mapped[int]
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    customer: Mapped[Customer] = relationship()
    comments: Mapped[list[Comment]] = relationship(order_by=Comment.id)


LOADING = {
    "lazy": (),
    "eager": (joinedload(Ticket.customer), selectinload(Ticket.comments)),
    "strict": (raiseload("*"),),  # any forgotten load becomes an error instead of a query
}


@contextmanager
def counted(engine: Engine) -> Iterator[list[str]]:
    statements: list[str] = []

    def note(_c: object, _cur: object, statement: str, *_: object) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", note)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", note)


def ticket_page(path: Path, tenant: str, size: int, loading: str) -> tuple[list[str], int]:
    """Return the rendered lines and the number of SQL statements they needed."""
    engine = create_engine(f"sqlite:///{path}")
    try:
        with counted(engine) as statements, Session(engine) as session:
            query = (
                select(Ticket)
                .where(Ticket.tenant == tenant)
                .order_by(Ticket.created_day.desc(), Ticket.id)
                .limit(size)
                .options(*LOADING[loading])
            )
            lines = [
                f"{t.subject} | {t.customer.name} | {len(t.comments)} comments"
                for t in session.scalars(query)
            ]
        return lines, len(statements)
    finally:
        engine.dispose()
