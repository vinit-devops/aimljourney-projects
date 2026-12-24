"""The simulated GPU, the synthetic traffic, and who sends a request when."""

import random
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
Positive = Annotated[float, Field(gt=0)]
Count = Annotated[int, Field(gt=0)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Profile(Strict):
    """How long one engine step takes and how much memory the KV cache has."""

    note: str
    step_base_ms: Positive
    prefill_ms_per_token: Positive
    decode_ms_per_sequence: Positive
    kv_blocks: Count
    block_tokens: Count
    max_sequences: Count
    gpu_hour_price: Positive

    def step_seconds(self, prefill_tokens: int, decoding: int) -> float:
        work = prefill_tokens * self.prefill_ms_per_token + decoding * self.decode_ms_per_sequence
        return (self.step_base_ms + work) / 1000


class Targets(Strict):
    ttft_s: Positive
    tpot_ms: Positive


class Mix(Strict):
    note: str
    prompt_median: Positive
    prompt_sigma: Positive
    document_share: Annotated[float, Field(ge=0, le=1)]
    document_tokens: tuple[int, int]
    output_median: Positive
    output_sigma: Positive
    max_prompt: Count
    max_output: Count
    targets: Targets


@dataclass(frozen=True)
class Request:
    id: int
    prompt: int
    output: int
    arrival: float = 0.0


def load_profile() -> Profile:
    return Profile.model_validate_json((FIXTURES / "profile.json").read_text())


def load_mix() -> Mix:
    return Mix.model_validate_json((FIXTURES / "workload.json").read_text())


def make_requests(mix: Mix, count: int, seed: int, rate: float | None = None) -> list[Request]:
    """Draw request sizes, plus Poisson arrival times when `rate` (requests per second) is set."""
    rng = random.Random(seed)
    clock = 0.0
    requests = []
    for number in range(count):
        if rng.random() < mix.document_share:
            prompt = rng.randint(*mix.document_tokens)
        else:
            prompt = round(mix.prompt_median * rng.lognormvariate(0, mix.prompt_sigma))
        output = round(mix.output_median * rng.lognormvariate(0, mix.output_sigma))
        if rate is not None:
            clock += rng.expovariate(rate)
        requests.append(
            Request(
                id=number,
                prompt=min(max(prompt, 8), mix.max_prompt),
                output=min(max(output, 2), mix.max_output),
                arrival=clock,
            )
        )
    return requests


class Arrivals:
    """Decides when each request reaches the server.

    Closed loop: `concurrency` clients each wait for an answer before asking again.
    Open loop (`concurrency=None`): requests arrive on their own schedule, ready or not.
    """

    def __init__(self, requests: list[Request], concurrency: int | None) -> None:
        if concurrency is not None and concurrency < 1:
            raise ValueError("concurrency must be at least 1")
        first = len(requests) if concurrency is None else concurrency
        self._upcoming = deque((r.arrival, r) for r in requests[:first])
        self._backlog = deque(requests[first:])

    def take(self, now: float) -> list[tuple[float, Request]]:
        ready = []
        while self._upcoming and self._upcoming[0][0] <= now:
            ready.append(self._upcoming.popleft())
        return ready

    def next_time(self) -> float | None:
        return self._upcoming[0][0] if self._upcoming else None

    def client_is_free(self, now: float) -> None:
        if self._backlog:
            self._upcoming.append((now, self._backlog.popleft()))
