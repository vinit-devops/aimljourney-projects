"""The cheapest route that still meets a time limit, for example through models and tools."""

import heapq
import json
import math
from collections.abc import Iterable
from pathlib import Path
from typing import NamedTuple

from .plan import FIXTURES, PlanError, Steps


class Link(NamedTuple):
    source: str
    target: str
    cost: int
    ms: int


class Route(NamedTuple):
    cost: int
    ms: int
    stops: tuple[str, ...]


def cheapest_route(
    links: Iterable[Link],
    start: str,
    goal: str,
    max_ms: float = math.inf,
    steps: Steps | None = None,
) -> Route | None:
    """Dijkstra's algorithm with a second measure.

    Plain Dijkstra keeps one best cost per stop. Here a dearer but faster way to reach a stop may be
    the only one that finishes in time, so a stop keeps every partial route that is faster than all
    cheaper ones. That can mean many routes per stop in the worst case.
    """
    steps = steps or Steps()
    outgoing: dict[str, list[Link]] = {}
    for link in links:
        if link.cost < 0 or link.ms < 0:
            raise PlanError(f"negative cost or time from {link.source} to {link.target}")
        outgoing.setdefault(link.source, []).append(link)
    fastest: dict[str, int] = {}
    queue = [Route(0, 0, (start,))]
    while queue:
        route = heapq.heappop(queue)
        steps.add()
        here = route.stops[-1]
        # Routes arrive cheapest first, so a later one is only useful if it is faster.
        if route.ms > max_ms or route.ms >= fastest.get(here, math.inf):
            continue
        if here == goal:
            return route
        fastest[here] = route.ms
        for link in outgoing.get(here, []):
            steps.add()
            heapq.heappush(
                queue,
                Route(route.cost + link.cost, route.ms + link.ms, (*route.stops, link.target)),
            )
    return None


def load_routes(path: Path = FIXTURES / "routes.json") -> tuple[list[Link], str, str]:
    data = json.loads(path.read_text())
    return [Link(**row) for row in data["links"]], data["start"], data["goal"]
