"""Three hours of traffic: quiet, a rush, and in the middle of it a wave of long documents."""

import random
from dataclasses import dataclass

DURATION = 3 * 3600.0
# (from minute, load relative to the average, share of requests with a long document)
PHASES = [(0, 0.5, 0.03), (60, 1.8, 0.03), (90, 1.8, 0.25), (120, 0.7, 0.03)]


@dataclass(frozen=True)
class Request:
    arrival: float
    prompt: int
    output: int

    @property
    def tokens(self) -> int:
        return self.prompt + self.output


def phase_at(seconds: float) -> tuple[float, float]:
    current = PHASES[0]
    for phase in PHASES:
        if seconds / 60 >= phase[0]:
            current = phase
    return current[1], current[2]


def make_traffic(requests_per_second: float, seed: int) -> list[Request]:
    """Poisson arrivals whose rate follows PHASES. The phases average out to a load of 1."""
    if requests_per_second <= 0:
        raise ValueError("traffic must be above zero")
    rng = random.Random(seed)
    peak = requests_per_second * max(load for _, load, _ in PHASES)
    now = 0.0
    requests = []
    while (now := now + rng.expovariate(peak)) < DURATION:
        load, documents = phase_at(now)
        if rng.random() > load * requests_per_second / peak:
            continue  # thinning: keep only the share that belongs to this phase
        if rng.random() < documents:
            prompt = rng.randint(4000, 8000)
        else:
            prompt = rng.randint(200, 1200)
        requests.append(Request(now, prompt, rng.randint(50, 350)))
    return requests
