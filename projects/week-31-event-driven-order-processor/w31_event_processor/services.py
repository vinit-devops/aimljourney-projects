"""The business: orders steer the saga, inventory and payments do the work, the view shows it."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from .broker import open_db
from .service import Event, Service, Transient

STOCK = {"lamp": 500, "desk": 6}
CARD_LIMIT = 50_000


class Placed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    shop: str
    sku: str
    qty: int = Field(gt=0)
    cents: int = Field(gt=0)


class PaymentProvider:
    """Stands in for an outside company. We can't roll it back, only call it again.

    It remembers idempotency keys, which is the one promise we need from it.
    """

    def __init__(self, folder: Path) -> None:
        self.fail_next = 0
        self.db = open_db(
            folder / "provider.db",
            "CREATE TABLE IF NOT EXISTS moves (key TEXT PRIMARY KEY, order_id TEXT, cents INTEGER);"
            "CREATE TABLE IF NOT EXISTS calls (key TEXT);",
        )

    def move(self, key: str, order_id: str, cents: int) -> bool:
        if self.fail_next:
            self.fail_next -= 1
            raise Transient("provider timed out")
        self.db.execute("INSERT INTO calls VALUES (?)", (key,))
        if cents > CARD_LIMIT:
            return False
        self.db.execute("INSERT OR IGNORE INTO moves VALUES (?, ?, ?)", (key, order_id, cents))
        return True

    def calls(self) -> int:
        return self.db.execute("SELECT count(*) FROM calls").fetchone()[0]


class Orders(Service):
    """The saga. It remembers what succeeded, because that is what has to be undone."""

    name = "orders"
    topics = ("storefront", "inventory-events", "payment-events")
    schema = """
    CREATE TABLE IF NOT EXISTS orders (id TEXT PRIMARY KEY, sku TEXT, qty INTEGER, cents INTEGER,
      state TEXT, reserved INTEGER DEFAULT 0, charged INTEGER DEFAULT 0,
      cancel_wanted INTEGER DEFAULT 0, reason TEXT DEFAULT '');
    CREATE TABLE IF NOT EXISTS emails (order_id TEXT);
    """

    def _state(self, order_id: str, state: str, reason: str = "") -> None:
        self.db.execute(
            "UPDATE orders SET state = ?, reason = CASE WHEN reason = '' THEN ? ELSE reason END"
            " WHERE id = ?",
            (state, reason, order_id),
        )
        self.emit("order-events", f"order.{state}", order_id, state=state)

    def _unwind(self, order_id: str, reason: str) -> None:
        """Undo in reverse, one step per reply: money first, then stock, then finished."""
        row = self.db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if row["state"] != "compensating" and (row["charged"] or row["reserved"]):
            self._state(order_id, "compensating", reason)
        if row["charged"]:
            self.emit("payment-commands", "refund", order_id, cents=row["cents"])
        elif row["reserved"]:
            self.emit("inventory-commands", "release", order_id)
        else:
            self._state(order_id, "cancelled", reason)

    def handle(self, event: Event) -> None:
        key = event.key
        if event.type == "order.placed":
            order = Placed.model_validate(event.data)
            self.db.execute(
                "INSERT OR REPLACE INTO orders (id, sku, qty, cents, state)"
                " VALUES (?, ?, ?, ?, 'new')",
                (key, order.sku, order.qty, order.cents),
            )
            self._state(key, "reserving")
            self.emit("inventory-commands", "reserve", key, sku=order.sku, qty=order.qty)
            return
        row = self.db.execute("SELECT * FROM orders WHERE id = ?", (key,)).fetchone()
        if event.type == "order.cancelled":
            self.db.execute("UPDATE orders SET cancel_wanted = 1 WHERE id = ?", (key,))
            if row["state"] == "confirmed":
                self._unwind(key, "customer")
            # Otherwise a reply is on its way, and the branch below will see the wish.
        elif event.type in ("stock.refused", "stock.released"):
            self.db.execute("UPDATE orders SET reserved = 0 WHERE id = ?", (key,))
            self._unwind(key, "out of stock")
        elif event.type == "payment.declined":
            self._unwind(key, "card declined")
        elif event.type == "payment.refunded":
            self.db.execute("UPDATE orders SET charged = 0 WHERE id = ?", (key,))
            self._unwind(key, "customer")
        elif event.type == "stock.reserved":
            self.db.execute("UPDATE orders SET reserved = 1 WHERE id = ?", (key,))
            if row["cancel_wanted"]:
                self._unwind(key, "customer")
            else:
                self._state(key, "charging")
                self.emit("payment-commands", "charge", key, cents=row["cents"])
        elif event.type == "payment.charged":
            self.db.execute("UPDATE orders SET charged = 1 WHERE id = ?", (key,))
            if row["cancel_wanted"]:
                self._unwind(key, "customer")
            else:
                self._state(key, "confirmed")
                self.db.execute("INSERT INTO emails VALUES (?)", (key,))
        else:
            raise ValueError(f"unknown event type {event.type!r}")


class Inventory(Service):
    name = "inventory"
    topics = ("inventory-commands",)
    schema = """
    CREATE TABLE IF NOT EXISTS stock (sku TEXT PRIMARY KEY, available INTEGER);
    CREATE TABLE IF NOT EXISTS holds (order_id TEXT PRIMARY KEY, sku TEXT, qty INTEGER);
    """

    def fill(self, stock: dict[str, int]) -> None:
        self.db.executemany("INSERT OR IGNORE INTO stock VALUES (?, ?)", stock.items())

    def handle(self, event: Event) -> None:
        if event.type == "release":
            hold = self.db.execute(
                "DELETE FROM holds WHERE order_id = ? RETURNING sku, qty", (event.key,)
            ).fetchone()
            if hold:
                self.db.execute(
                    "UPDATE stock SET available = available + ? WHERE sku = ?",
                    (hold["qty"], hold["sku"]),
                )
            self.emit("inventory-events", "stock.released", event.key)
            return
        sku, qty = event.data["sku"], event.data["qty"]
        taken = self.db.execute(
            "UPDATE stock SET available = available - ? WHERE sku = ? AND available >= ?",
            (qty, sku, qty),
        ).rowcount
        if taken:
            self.db.execute("INSERT OR REPLACE INTO holds VALUES (?, ?, ?)", (event.key, sku, qty))
        kind = "stock.reserved" if taken else "stock.refused"
        self.emit("inventory-events", kind, event.key)


class Payments(Service):
    name = "payments"
    topics = ("payment-commands",)
    provider: PaymentProvider  # set by the system that wires the services

    def handle(self, event: Event) -> None:
        cents = int(event.data["cents"])
        # The key comes from the event, so a redelivery asks for the same payment again.
        key = event.id if self.safe else f"call-{self.provider.calls()}"
        sign = -1 if event.type == "refund" else 1
        accepted = self.provider.move(key, event.key, sign * cents)
        self.crash("payments:after_effect")
        kind = "payment.refunded" if sign < 0 else "payment.charged"
        self.emit("payment-events", kind if accepted else "payment.declined", event.key)


class OrderPage(Service):
    """A read copy for customers. It is behind by design, so it says how far it has read."""

    name = "order-page"
    topics = ("order-events",)
    schema = "CREATE TABLE IF NOT EXISTS pages (id TEXT PRIMARY KEY, state TEXT, version INTEGER);"

    def handle(self, event: Event) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO pages VALUES (?, ?, ?)",
            (event.key, event.data["state"], event.seq),
        )

    def read(self, order_id: str, at_least: int = 0) -> str:
        """`at_least` is the version the caller already saw, so time never runs backwards."""
        row = self.db.execute("SELECT * FROM pages WHERE id = ?", (order_id,)).fetchone()
        if (row["version"] if row else 0) < at_least:
            return "updating"
        return row["state"] if row else "unknown"
