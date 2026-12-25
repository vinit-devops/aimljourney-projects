"""Wire the services together, feed them orders and audit the result."""

import json
import random
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from .broker import Broker
from .service import DEAD, CrashHook, Data, Event, no_crash
from .services import CARD_LIMIT, STOCK, Inventory, OrderPage, Orders, PaymentProvider, Payments


def storefront_events(count: int, seed: int = 31) -> list[Event]:
    """Invented orders. A few cost too much, a few want scarce desks and some are cancelled."""
    rng, events = random.Random(seed), []
    for number in range(1, count + 1):
        key = f"order-{number:03d}"
        data: Data = {
            "shop": rng.choice(("fern", "gale", "holm")),
            "sku": "desk" if number % 5 == 0 else "lamp",
            "qty": rng.randrange(1, 4),
            "cents": CARD_LIMIT + 1 if number % 7 == 0 else rng.randrange(500, 9000),
        }
        events.append(Event(id=f"{key}/1", type="order.placed", key=key, seq=1, data=data))
        if number % 4 == 0:
            events.append(Event(id=f"{key}/2", type="order.cancelled", key=key, seq=2))
    return events


class System:
    def __init__(
        self,
        folder: Path,
        crash: CrashHook = no_crash,
        safe: bool = True,
        stock: dict[str, int] | None = None,
        chaos: random.Random | None = None,
    ) -> None:
        self.stock, self.chaos = stock or STOCK, chaos
        self.broker = Broker(folder / "broker.db")
        self.provider = PaymentProvider(folder)
        self.orders = Orders(folder, self.broker, crash, safe)
        self.inventory = Inventory(folder, self.broker, crash, safe)
        self.inventory.fill(self.stock)
        self.payments = Payments(folder, self.broker, crash, safe)
        self.payments.provider = self.provider
        self.page = OrderPage(folder, self.broker, crash, safe)
        self.services = (self.orders, self.inventory, self.payments, self.page)

    def publish(self, events: list[Event]) -> None:
        for event in events:
            self.broker.publish("storefront", event.key, event.model_dump_json())

    def run(self, skip: tuple[str, ...] = (), rounds: int = 500) -> None:
        """Let every service work until nothing moves. A failing lane gets extra rounds."""
        quiet = 0
        for _ in range(rounds):
            active = [s for s in self.services if s.name not in skip]
            moved = sum(service.step() + service.relay(self.chaos) for service in active)
            quiet = 0 if moved else quiet + 1
            if quiet > 5:
                return
        raise RuntimeError("the system did not settle")

    def replay(self, copies: int, seed: int) -> int:
        """Publish the whole history again, shuffled. Returns how many records that was."""
        records = [r for r in self.broker.everything() if r.topic != DEAD] * copies
        random.Random(seed).shuffle(records)
        for record in records:
            self.broker.publish(record.topic, record.key, record.body)
        return len(records)

    def dead_letters(self) -> list[dict[str, str]]:
        return [json.loads(record.body) for record in self.broker.everything(DEAD)]

    def redrive(self, repair: Callable[[Event], Event]) -> int:
        """Send repaired dead letters again under the same id and sequence number."""
        letters = self.dead_letters()
        for letter in letters:
            event = repair(Event.model_validate_json(letter["event"]))
            self.broker.publish(letter["topic"], event.key, event.model_dump_json())
        return len(letters)

    def states(self) -> dict[str, str]:
        return {r["id"]: r["state"] for r in self.orders.db.execute("SELECT * FROM orders")}

    def effects(self) -> dict[str, object]:
        """Everything a customer or an accountant would notice."""
        money = self.provider.db.execute("SELECT order_id, cents FROM moves ORDER BY key")
        stock = self.inventory.db.execute("SELECT sku, available FROM stock ORDER BY sku")
        emails = self.orders.db.execute("SELECT order_id FROM emails ORDER BY order_id")
        return {
            "orders": self.states(),
            "money": sorted(tuple(row) for row in money),
            "stock": [tuple(row) for row in stock],
            "emails": [row["order_id"] for row in emails],
        }

    def audit(self) -> list[str]:
        """Rules that must hold once the system is quiet. An empty list means all is well."""
        problems = []
        moves: dict[str, list[int]] = {}
        for row in self.provider.db.execute("SELECT * FROM moves"):
            moves.setdefault(row["order_id"], []).append(row["cents"])
        holds = {r["order_id"]: r for r in self.inventory.db.execute("SELECT * FROM holds")}
        emails = Counter(r["order_id"] for r in self.orders.db.execute("SELECT * FROM emails"))
        held: Counter[str] = Counter()
        for row in self.orders.db.execute("SELECT * FROM orders ORDER BY id").fetchall():
            name, confirmed = row["id"], row["state"] == "confirmed"
            charges = [c for c in moves.get(name, []) if c > 0]
            if row["state"] not in ("confirmed", "cancelled"):
                problems.append(f"{name} is stuck in {row['state']}")
            if len(charges) > 1:
                problems.append(f"{name} charged {len(charges)} times")
            if sum(moves.get(name, [])) != (row["cents"] if confirmed else 0):
                problems.append(f"{name} has the wrong balance")
            if (name in holds) != confirmed:
                problems.append(f"{name} has the wrong stock hold")
            if emails[name] > 1:
                problems.append(f"{name} got {emails[name]} emails")
        for hold in holds.values():
            held[hold["sku"]] += hold["qty"]
        for row in self.inventory.db.execute("SELECT * FROM stock"):
            missing = self.stock[row["sku"]] - held[row["sku"]] - row["available"]
            if missing:
                problems.append(f"{missing} {row['sku']}s are neither in stock nor held")
        return problems

    def close(self) -> None:
        for service in self.services:
            service.db.close()
        self.broker.db.close()
        self.provider.db.close()
