"""Estimate quality, latency and cost for one pattern.

This is a planning model, not a benchmark. It turns written assumptions into numbers you can
argue about. Quality is an expected value; only latency is sampled, from a seeded generator.
"""

import math
import random
from collections.abc import Sequence

from .contracts import Assumptions, Brief, Measurement, Need, Question
from .patterns import NEEDS, Pattern

SAMPLES_PER_QUESTION = 20


def question_cost(pattern: Pattern, need: Need, a: Assumptions) -> float:
    steps = pattern.steps[need]
    tokens_in = sum(s.input_tokens for s in steps)
    tokens_out = sum(s.output_tokens for s in steps)
    return (
        tokens_in * a.input_usd_per_million_tokens + tokens_out * a.output_usd_per_million_tokens
    ) / 1_000_000


def question_seconds(pattern: Pattern, need: Need, a: Assumptions, rng: random.Random) -> float:
    """Model calls run one after another. Each one gets its own slow or fast draw."""
    total = a.retrieval_seconds if pattern.retrieves else 0.0
    total += pattern.tool_calls[need] * a.tool_seconds
    for step in pattern.steps[need]:
        base = a.first_token_seconds + step.output_tokens / a.output_tokens_per_second
        total += base * math.exp(rng.gauss(0, a.latency_spread))
    return total


def percentile(values: Sequence[float], q: float) -> float:
    """Nearest-rank percentile: the smallest value with at least q percent at or below it."""
    if not values or not 0 < q <= 100:
        raise ValueError("percentile needs values and 0 < q <= 100")
    ordered = sorted(values)
    return ordered[math.ceil(q / 100 * len(ordered)) - 1]


def measure(
    pattern: Pattern,
    questions: Sequence[Question],
    brief: Brief,
    assumptions: Assumptions,
    seed: int = 7,
) -> Measurement:
    if not questions:
        raise ValueError("cannot measure a pattern without questions")
    rates = assumptions.success_by_need[pattern.name]
    present: list[Need] = [need for need in NEEDS if any(q.need == need for q in questions)]
    rng = random.Random(seed)
    seconds = [
        question_seconds(pattern, q.need, assumptions, rng)
        for q in questions
        for _ in range(SAMPLES_PER_QUESTION)
    ]
    # General questions need no source, so they are always counted as grounded.
    grounded = [pattern.cites_sources or q.need == "general" for q in questions]
    cost = sum(question_cost(pattern, q.need, assumptions) for q in questions) / len(questions)
    return Measurement(
        pattern=pattern.name,
        success_rate=sum(rates[q.need] for q in questions) / len(questions),
        success_by_need={need: rates[need] for need in present},
        weakest_need_rate=min(rates[need] for need in present),
        grounded_rate=sum(grounded) / len(grounded),
        median_seconds=percentile(seconds, 50),
        p95_seconds=percentile(seconds, 95),
        cost_per_question_usd=cost,
        monthly_cost_usd=cost * brief.monthly_questions,
        components=len(pattern.components),
    )
