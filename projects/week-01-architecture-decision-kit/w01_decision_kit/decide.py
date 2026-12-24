"""Check measurements against the brief, choose a pattern and test how stable the choice is."""

from collections.abc import Sequence
from dataclasses import dataclass

from .contracts import (
    Assumptions,
    Brief,
    Decision,
    Evaluation,
    Measurement,
    Question,
    RequirementResult,
)
from .patterns import PATTERNS
from .simulate import measure


def check(m: Measurement, brief: Brief) -> list[RequirementResult]:
    c = brief.constraints

    def at_least(name: str, actual: float, target: float) -> RequirementResult:
        return RequirementResult(
            requirement=name,
            target=f">= {target:.0%}",
            actual=f"{actual:.0%}",
            passed=actual >= target,
        )

    def at_most(name: str, actual: float, target: float, form: str) -> RequirementResult:
        return RequirementResult(
            requirement=name,
            target="<= " + form.format(target),
            actual=form.format(actual),
            passed=actual <= target,
        )

    return [
        at_least("Success rate", m.success_rate, c.min_success_rate),
        at_least("Weakest question type", m.weakest_need_rate, c.min_weakest_need_rate),
        at_least("Answers with a source", m.grounded_rate, c.min_grounded_rate),
        at_most("Median latency", m.median_seconds, c.max_median_seconds, "{:.1f} s"),
        at_most("p95 latency", m.p95_seconds, c.max_p95_seconds, "{:.1f} s"),
        at_most(
            "Cost per question", m.cost_per_question_usd, c.max_cost_per_question_usd, "${:.4f}"
        ),
        at_most("Monthly model cost", m.monthly_cost_usd, c.max_monthly_cost_usd, "${:,.0f}"),
        at_most("Components to run", m.components, c.max_components, "{:.0f}"),
    ]


def decide(brief: Brief, questions: Sequence[Question], assumptions: Assumptions) -> Decision:
    """Pick the simplest pattern that meets every requirement, then the cheapest."""
    evaluations: list[Evaluation] = []
    for pattern in PATTERNS:
        measurement = measure(pattern, questions, brief, assumptions)
        evaluations.append(
            Evaluation(measurement=measurement, requirements=check(measurement, brief))
        )
    passing = [e for e in evaluations if e.passed]
    if not passing:
        closest = min(evaluations, key=lambda e: sum(not r.passed for r in e.requirements))
        misses = ", ".join(r.requirement for r in closest.requirements if not r.passed)
        return Decision(
            product=brief.product,
            chosen=None,
            reason=(
                "No pattern meets every requirement. "
                f"Closest: {closest.measurement.pattern}, which misses: {misses}."
            ),
            evaluations=evaluations,
        )
    best = min(
        passing, key=lambda e: (e.measurement.components, e.measurement.cost_per_question_usd)
    )
    return Decision(
        product=brief.product,
        chosen=best.measurement.pattern,
        reason=f"Fewest components among {len(passing)} pattern(s) that meet every requirement.",
        evaluations=evaluations,
    )


@dataclass(frozen=True)
class SensitivityRow:
    change: str
    chosen: str


def sensitivity(
    brief: Brief, questions: Sequence[Question], assumptions: Assumptions
) -> list[SensitivityRow]:
    """Change one thing at a time and see whether the decision survives."""

    def outcome(label: str, b: Brief, q: Sequence[Question], a: Assumptions) -> SensitivityRow:
        return SensitivityRow(label, decide(b, q, a).chosen or "none")

    def scaled(field: str, factor: float) -> Assumptions:
        return assumptions.model_copy(update={field: getattr(assumptions, field) * factor})

    documents_only = [q for q in questions if q.need in ("general", "policy")]
    tight = brief.constraints.model_copy(update={"max_p95_seconds": 6.0})
    return [
        outcome("Baseline", brief, questions, assumptions),
        outcome("Drop account and multi-step questions", brief, documents_only, assumptions),
        outcome(
            "Require p95 under 6 s",
            brief.model_copy(update={"constraints": tight}),
            questions,
            assumptions,
        ),
        outcome(
            "Model tokens cost twice as much",
            brief,
            questions,
            assumptions.model_copy(
                update={
                    "input_usd_per_million_tokens": assumptions.input_usd_per_million_tokens * 2,
                    "output_usd_per_million_tokens": assumptions.output_usd_per_million_tokens * 2,
                }
            ),
        ),
        outcome("Tools take four times longer", brief, questions, scaled("tool_seconds", 4)),
    ]
