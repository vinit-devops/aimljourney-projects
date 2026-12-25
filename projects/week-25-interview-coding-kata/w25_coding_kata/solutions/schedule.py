"""Heap: decide which request one model worker runs next."""

import heapq

Job = tuple[str, int, int, int]  # name, priority (higher first), arrives at, runs for


def schedule(jobs: list[Job]) -> list[str]:
    """Non-preemptive priority scheduling, O(n log n). Ties go to the earlier arrival, then name."""
    arrivals = sorted(jobs, key=lambda job: job[2])
    queue: list[tuple[int, int, str, int]] = []
    order = []
    now = position = 0
    while queue or position < len(arrivals):
        if not queue:  # idle: jump to the next arrival instead of ticking
            now = max(now, arrivals[position][2])
        while position < len(arrivals) and arrivals[position][2] <= now:
            name, priority, arrives, runs = arrivals[position]
            heapq.heappush(queue, (-priority, arrives, name, runs))
            position += 1
        _, _, name, runs = heapq.heappop(queue)
        order.append(name)
        now += runs
    return order
