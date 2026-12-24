"""Group failures by cause and turn the groups into work somebody can finish."""

from dataclasses import dataclass

from .graders import UNSAFE, Results

# Harm per failure is a judgement by the product team, not a measurement.
SEVERITY = {UNSAFE: 10, "wrong refund amount": 5, "wrong decision about a handoff": 3}


@dataclass(frozen=True)
class Item:
    cause: str
    stratum: str
    cases: int
    runs: int
    severity: int
    examples: list[str]

    @property
    def weight(self) -> int:
        return self.runs * self.severity


def build_backlog(results: Results) -> list[Item]:
    """One item for each pair of cause and stratum, ordered by frequency times harm."""
    groups: dict[tuple[str, str], list[str]] = {}
    for runs, failures in zip(results.trajectories, results.failures, strict=True):
        for run, reasons in zip(runs, failures, strict=True):
            if reasons:  # count each failed run once, under its first and most serious reason
                groups.setdefault((reasons[0], run.case.stratum), []).append(run.case.id)
    items = [
        Item(
            cause,
            stratum,
            len(set(ids)),
            len(ids),
            SEVERITY.get(cause, 1),
            # Cases that failed in most repeats are the easiest ones to reproduce.
            sorted(set(ids), key=lambda x: (-ids.count(x), x))[:3],
        )
        for (cause, stratum), ids in groups.items()
    ]
    return sorted(items, key=lambda i: (-i.weight, i.cause, i.stratum))
