"""Tables, transactions and a reversible schema migration on SQLite."""

import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy import ForeignKey, UniqueConstraint, event, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

LATEST = 2


class Base(DeclarativeBase):
    pass


class Document(Base):
    __tablename__ = "documents"
    # The database enforces both rules even if two writers race past the application's checks.
    __table_args__ = (
        UniqueConstraint("tenant", "source_id"),
        UniqueConstraint("tenant", "content_hash"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant: Mapped[str]
    source_id: Mapped[str]
    title: Mapped[str]
    department: Mapped[str]
    year: Mapped[int]
    content_hash: Mapped[str]
    version: Mapped[int] = mapped_column(default=1)


class ChunkRow(Base):
    __tablename__ = "chunks"
    __table_args__ = (UniqueConstraint("document_id", "position"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    position: Mapped[int]
    start: Mapped[int]
    end: Mapped[int]
    text: Mapped[str]
    vector: Mapped[bytes]  # Version 2. Version 1 stored the same numbers as JSON text.


def open_engine(path: Path) -> AsyncEngine:
    engine = create_async_engine(f"sqlite+aiosqlite:///{path}", connect_args={"timeout": 30})

    @event.listens_for(engine.sync_engine, "connect")
    def configure(connection: Any, _: object) -> None:  # noqa: ANN401
        # By default the driver starts transactions late and not at all for CREATE or ALTER.
        # Taking control here is what makes a failed migration roll back completely.
        connection.isolation_level = None
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.close()

    @event.listens_for(engine.sync_engine, "begin")
    def begin(connection: Any) -> None:  # noqa: ANN401
        # A writer takes the lock first, so it never reads old data and then fails to write.
        write = connection.get_execution_options().get("write", False)
        connection.exec_driver_sql("BEGIN IMMEDIATE" if write else "BEGIN")

    return engine


V1 = (
    """CREATE TABLE documents (id INTEGER PRIMARY KEY, tenant TEXT NOT NULL,
       source_id TEXT NOT NULL, title TEXT NOT NULL, department TEXT NOT NULL,
       year INTEGER NOT NULL, content_hash TEXT NOT NULL, version INTEGER NOT NULL,
       UNIQUE (tenant, source_id), UNIQUE (tenant, content_hash))""",
    """CREATE TABLE chunks (id INTEGER PRIMARY KEY, document_id INTEGER NOT NULL
       REFERENCES documents (id) ON DELETE CASCADE, position INTEGER NOT NULL,
       start INTEGER NOT NULL, "end" INTEGER NOT NULL, text TEXT NOT NULL,
       vector TEXT NOT NULL, UNIQUE (document_id, position))""",
)


async def create_v1(connection: AsyncConnection) -> None:
    for statement in V1:
        await connection.execute(text(statement))


async def drop_v1(connection: AsyncConnection) -> None:
    await connection.execute(text("DROP TABLE chunks"))
    await connection.execute(text("DROP TABLE documents"))


async def _rebuild_vectors(
    connection: AsyncConnection, kind: str, convert: Callable[[Any], object]
) -> None:
    """SQLite cannot change a column's type, so add a new column, fill it and swap."""
    await connection.execute(text(f"ALTER TABLE chunks ADD COLUMN new {kind} NOT NULL DEFAULT ''"))
    rows = (await connection.execute(text("SELECT id, vector FROM chunks"))).all()
    if rows:
        values = [{"id": i, "new": convert(v)} for i, v in rows]
        await connection.execute(text("UPDATE chunks SET new = :new WHERE id = :id"), values)
    await connection.execute(text("ALTER TABLE chunks DROP COLUMN vector"))
    await connection.execute(text("ALTER TABLE chunks RENAME COLUMN new TO vector"))


async def json_to_bytes(connection: AsyncConnection) -> None:
    await _rebuild_vectors(
        connection, "BLOB", lambda v: np.array(json.loads(v), dtype="<f4").tobytes()
    )


async def bytes_to_json(connection: AsyncConnection) -> None:
    await _rebuild_vectors(
        connection, "TEXT", lambda v: json.dumps(np.frombuffer(v, dtype="<f4").tolist())
    )


Step = Callable[[AsyncConnection], Awaitable[None]]
MIGRATIONS: dict[int, tuple[Step, Step]] = {
    1: (create_v1, drop_v1),
    2: (json_to_bytes, bytes_to_json),
}


async def schema_version(engine: AsyncEngine) -> int:
    async with engine.connect() as connection:
        return int((await connection.execute(text("PRAGMA user_version"))).scalar_one())


async def migrate(engine: AsyncEngine, target: int = LATEST) -> list[str]:
    """Move one version at a time. Each step commits with its version number."""
    if not 0 <= target <= LATEST:
        raise ValueError(f"no schema version {target}")
    done: list[str] = []
    while (now := await schema_version(engine)) != target:
        up = target > now
        after = now + 1 if up else now - 1
        step = MIGRATIONS[after][0] if up else MIGRATIONS[now][1]
        async with engine.connect() as plain:
            connection = await plain.execution_options(write=True)
            async with connection.begin():
                await step(connection)
                await connection.execute(text(f"PRAGMA user_version = {after}"))
        done.append(f"{now} to {after}")
    return done
