"""Alerts on symptoms, causes from traces, and a scripted person who applies the fix."""

from collections import defaultdict
from dataclasses import dataclass, field
from statistics import median

from .simulate import FIXES, World
from .tracing import Span

SLO = 0.90  # nine of ten runs should help the customer
NORMAL = (5 * 60.0, 20 * 60.0)  # a period known to be healthy, for comparison
REACTION_MINUTES = 3


@dataclass
class Incident:
    alert: str
    detected: int
    symptom: str
    cause: str = "unknown"
    evidence: str = ""
    acted: int | None = None
    recovered: int | None = None
    quiet: int = 0


@dataclass
class Monitor:
    """Everything here is computed from spans and the queue age. It can't see the faults."""

    world: World
    max_age: float = 90.0
    max_burn: float = 3.0
    respond: bool = True
    incidents: list[Incident] = field(default_factory=list)

    def burn_rate(self, minutes: int) -> float:
        """How fast the error budget is being spent. At 1.0 it lasts exactly as planned."""
        runs = self.world.finished("run", self.world.now - minutes * 60)
        if len(runs) < 10:
            return 0.0  # two bad runs out of three are no evidence
        return bad_share(runs) / (1 - SLO)

    def symptoms(self) -> dict[str, str]:
        found: dict[str, str] = {}
        if self.world.oldest > self.max_age:
            found["queue age"] = f"oldest job has waited {self.world.oldest:.0f} s"
        # The long window proves that it matters, the short one that it's still going on.
        slow, fast = self.burn_rate(15), self.burn_rate(5)
        if min(slow, fast) >= self.max_burn:
            found["outcome burn"] = f"error budget burns {slow:.1f}x too fast"
        now, usual = self.tokens_per_run(self.world.now - 600), self.tokens_per_run(*NORMAL)
        for name, tokens in now.items():
            if tokens > 3 * usual.get(name, tokens):
                found["token cost"] = f"{name} uses {tokens / usual[name]:.1f}x tokens per run"
        return found

    def tokens_per_run(self, since: float, until: float | None = None) -> dict[str, float]:
        until = self.world.now if until is None else until
        chats = [s for s in self.world.finished("chat", since) if s.end <= until]
        owners = by_tenant(chats)
        return {
            name: sum(tokens(s) for s in group) / len({s.trace_id for s in group})
            for name, group in owners.items()
        }

    def diagnose(self) -> tuple[str, str]:
        """Compare the last ten minutes with a healthy period and name the largest change."""
        world, since = self.world, self.world.now - 600
        options: list[tuple[float, str, str]] = []

        def period(name: str) -> tuple[list[Span], list[Span]]:
            healthy = [s for s in world.finished(name, NORMAL[0]) if s.end <= NORMAL[1]]
            return world.finished(name, since), healthy

        chats, usual_chats = period("chat")
        if chats and usual_chats:
            ratio = median(s.seconds for s in chats) / median(s.seconds for s in usual_chats)
            options.append((ratio / 2.5, "slow model", f"model calls take {ratio:.1f}x as long"))
        tools, _ = period("tool")
        if tools:
            share = sum(bool(s.error) for s in tools) / len(tools)
            options.append((share / 0.2, "broken tool", f"{share:.0%} of order_lookup calls fail"))
        runs, usual_runs = period("run")
        for version in {str(s.attributes["gen_ai.prompt.version"]) for s in runs}:
            group = [s for s in runs if s.attributes["gen_ai.prompt.version"] == version]
            if version not in {s.attributes["gen_ai.prompt.version"] for s in usual_runs}:
                new, old = bad_share(group), bad_share(usual_runs)
                text = f"{new:.0%} bad outcomes with {version}, {old:.0%} before, no errors logged"
                options.append(((new - old) / 0.2, "bad prompt", text))
        now, usual = (calls_per_run(x) for x in (chats, usual_chats))
        for name in now.keys() & usual.keys():
            ratio = now[name] / usual[name]
            text = f"{name} makes {now[name]:.1f} model calls per run, usually {usual[name]:.1f}"
            options.append((ratio / 2.5, "endless loop", text))
        score, cause, evidence = max(options, default=(0.0, "", ""))
        return (cause, evidence) if score >= 1 else ("unknown", "nothing stands out")

    def check(self) -> None:
        """Once a minute: open, act on and close incidents."""
        minute = round(self.world.now / 60)
        symptoms = self.symptoms()
        still_open = {i.alert: i for i in self.incidents if i.recovered is None}
        for alert, text in symptoms.items():
            if alert not in still_open:
                cause, evidence = self.diagnose()
                self.incidents.append(Incident(alert, minute, text, cause, evidence))
        for alert, incident in still_open.items():
            if incident.cause == "unknown":
                incident.cause, incident.evidence = self.diagnose()
            due = minute >= incident.detected + REACTION_MINUTES
            if self.respond and due and incident.acted is None and incident.cause in FIXES:
                self.world.fixed.add(incident.cause)
                incident.acted = minute
            incident.quiet = 0 if alert in symptoms else incident.quiet + 1
            if incident.quiet == 3:
                incident.recovered = minute


def bad_share(runs: list[Span]) -> float:
    return sum(s.attributes["run.outcome"] == "bad" for s in runs) / len(runs) if runs else 0.0


def tokens(span: Span) -> int:
    a = span.attributes
    return int(a["gen_ai.usage.input_tokens"]) + int(a["gen_ai.usage.output_tokens"])


def by_tenant(chosen: list[Span]) -> dict[str, list[Span]]:
    groups: defaultdict[str, list[Span]] = defaultdict(list)
    for span in chosen:
        groups[str(span.attributes.get("tenant.id", "unknown"))].append(span)
    return dict(groups)


def calls_per_run(chats: list[Span]) -> dict[str, float]:
    groups = by_tenant(chats)
    return {name: len(g) / len({s.trace_id for s in g}) for name, g in groups.items()}


def watch(world: World, monitor: Monitor, minutes: int = 180) -> None:
    for _ in range(minutes):
        world.minute()
        monitor.check()
