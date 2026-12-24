"""Token counts, waiting time and cost for two invented model profiles on a simulated clock.

Every speed and price here is an example number. Replace them with your own measurements.
"""

import json
from dataclasses import dataclass

from .tokenizer import FIXTURES, Tokenizer


@dataclass(frozen=True)
class Profile:
    name: str
    merges: int  # Models ship their own tokenizers, so the same text has different counts.
    overhead_seconds: float  # Network, queueing and scheduling before any work starts.
    read_tokens_per_second: float  # Prefill speed.
    write_tokens_per_second: float  # Decode speed.
    input_usd: float  # Prices are per million tokens.
    cached_input_usd: float
    output_usd: float


PROFILES = (
    Profile("swift", 150, 0.15, 4000, 120, 0.50, 0.05, 2.00),
    Profile("deep", 300, 0.40, 1500, 40, 3.00, 0.30, 15.00),
)


@dataclass(frozen=True)
class Prompt:
    name: str
    stable: str  # Text identical to the start of the previous request.
    new: str


def build_prompts(turns: int = 10) -> list[Prompt]:
    """A first question, the same question with documents, and a late turn with its history."""
    data = json.loads((FIXTURES / "prompts.json").read_text(encoding="utf-8"))
    documents = "\n".join(data["documents"])
    ask = f"\nCustomer: {data['question']}"
    turn = f"\n{documents}{ask}"
    history = (turn + f"\nAssistant: {data['answer']}") * (turns - 1)
    return [
        Prompt("question only", data["system"], ask),
        Prompt("with documents", data["system"], turn),
        Prompt(f"turn {turns}, history", data["system"] + history, turn),
    ]


@dataclass(frozen=True)
class Usage:
    fresh_input: int
    cached_input: int
    output: int

    @property
    def input(self) -> int:
        return self.fresh_input + self.cached_input


@dataclass(frozen=True)
class Timing:
    ttft: float
    per_output_token: float
    total: float


def count(prompt: Prompt, tokenizer: Tokenizer, output: int, cached: bool) -> Usage:
    stable, new = len(tokenizer.encode(prompt.stable)), len(tokenizer.encode(prompt.new))
    return Usage(new, stable, output) if cached else Usage(stable + new, 0, output)


def cost_usd(usage: Usage, p: Profile) -> float:
    return (
        usage.fresh_input * p.input_usd
        + usage.cached_input * p.cached_input_usd
        + usage.output * p.output_usd
    ) / 1_000_000


def simulate_arrivals(usage: Usage, p: Profile) -> list[float]:
    """The simulated second at which each output token reaches the client."""
    first = p.overhead_seconds + usage.fresh_input / p.read_tokens_per_second
    return [first + i / p.write_tokens_per_second for i in range(usage.output)]


def measure(arrivals: list[float]) -> Timing:
    """What a client can work out from arrival times alone. It works on real ones too."""
    if not arrivals:
        raise ValueError("no tokens arrived, so there is no time to first token")
    gaps = max(len(arrivals) - 1, 1)
    return Timing(arrivals[0], (arrivals[-1] - arrivals[0]) / gaps, arrivals[-1])
