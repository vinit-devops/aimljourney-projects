"""Judge claims against evidence, choose an option, and ask about whatever is still open."""

from datetime import timedelta
from typing import Literal

from pydantic import BaseModel

from .contracts import Claim, Control, Evidence, Hearing, Option
from .disaster import worst_drill, worst_loss
from .economics import break_even, cost_range, euros
from .probes import probe_login, probe_tools

Status = Literal["met", "missed", "unsupported"]
Verdict = Literal["ready", "ready with conditions", "not ready"]
STOP_SUBJECT = "emergency stop"


class Finding(BaseModel):
    control: str
    status: Status
    code: str
    detail: str
    value: float | None = None


class Condition(BaseModel):
    what: str
    who: str
    by: str


class OptionResult(BaseModel):
    option: str
    findings: list[Finding]
    verdict: Verdict
    conditions: list[Condition]
    base_cost_cents: int


class Decision(BaseModel):
    title: str
    outcome: Literal["approved", "approved with conditions", "not approved"]
    chosen: str | None
    reason: str
    options: list[OptionResult]
    owner_gaps: list[str]
    questions: list[str]


def measure(hearing: Hearing, option: Option) -> list[Evidence]:
    """Produce evidence here and now, so nobody has to take the team's word for it."""
    region, _ = worst_drill(option.design, "region")
    provider, _ = worst_drill(option.design, "provider")
    got_in = probe_login(option.design.skipped_login_checks)
    wrong = probe_tools()
    high = cost_range(hearing, option)["high"] / 100
    results: list[tuple[str, float, str]] = [
        ("login", len(got_in), ", ".join(got_in)),
        ("tools", len(wrong), ", ".join(wrong)),
        ("region-rto", region.rto, ""),
        ("region-rpo", worst_loss(option.design), ""),
        ("provider-rto", provider.rto, ""),
        ("cost", high, ""),
    ]
    return [
        Evidence(
            id=f"run:{control}", option=option.name, control=control,
            kind="calculated" if control == "cost" else "measured",
            value=value, made_on=hearing.held_on, note=note,
        )
        for control, value, note in results
    ]  # fmt: skip


def judge(
    claim: Claim | None, control: Control, option: str, evidence: list[Evidence], hearing: Hearing
) -> Finding:
    """Decide whether the evidence carries the claim, and only then whether the claim is enough."""

    def reject(code: str, detail: str) -> Finding:
        return Finding(control=control.id, status="unsupported", code=code, detail=detail)

    if claim is None:
        return reject("silent", "nothing was said about it")
    if claim.evidence is None:
        return reject("opinion", f"claims {claim.value:g} {control.unit}, cites nothing")
    named = [e for e in evidence if e.id == claim.evidence]
    if not named:
        return reject("unknown", f"cites {claim.evidence}, which nobody has seen")
    source = next((e for e in named if e.option == option), None)
    if source is None:
        return reject("borrowed", f"cites evidence about {named[0].option}")
    if source.control != control.id:
        return reject("off-topic", f"cites evidence about {source.control}")
    if source.kind not in control.accepts:
        wanted = " or ".join(control.accepts)
        return reject("weak", f"cites a {source.kind}, the board needs {wanted}")
    age = (hearing.held_on - source.made_on).days
    if not 0 <= age <= control.max_age_days:
        return reject("old", f"evidence is {age} days old, at most {control.max_age_days} allowed")
    if source.value > claim.value:
        return reject(
            "contradicted",
            f"claims {claim.value:g}, its own evidence says {source.value:g} {control.unit}",
        )
    met = source.value <= control.limit
    detail = f"{source.value:g} {control.unit}, limit {control.limit:g}"
    if source.note and not met:
        detail += f": {source.note}"
    return Finding(
        control=control.id, status="met" if met else "missed",
        code="ok" if met else "over", detail=detail, value=source.value,
    )  # fmt: skip


def owner_gaps(hearing: Hearing) -> list[str]:
    """Each control and the stop button need exactly one name, and outsiders need an end date."""
    gaps: list[str] = []
    rows = {o.subject: o for o in hearing.owners}
    for subject in [c.id for c in hearing.controls] + [STOP_SUBJECT]:
        row = rows.get(subject)
        if row is None or not row.accountable:
            gaps.append(f"{subject}: nobody is accountable")
        elif len(row.accountable) > 1:
            gaps.append(f"{subject}: {len(row.accountable)} people are accountable, so nobody is")
        elif row.accountable[0] in hearing.external and row.until is None:
            gaps.append(f"{subject}: {row.accountable[0]} is external, with no end date")
        elif row.accountable[0] not in hearing.people + hearing.external:
            gaps.append(f"{subject}: {row.accountable[0]} isn't on the project")
    return gaps


def assess(hearing: Hearing, option: Option) -> OptionResult:
    evidence = measure(hearing, option) + hearing.documents
    claims = {c.control: c for c in option.claims}
    findings = [
        judge(claims.get(c.id), c, option.name, evidence, hearing) for c in hearing.controls
    ]
    controls = {c.id: c for c in hearing.controls}
    owners = {o.subject: o.accountable for o in hearing.owners}
    gaps = [f for f in findings if f.status != "met"]
    # Missing paperwork can follow later. A missed limit or an unproven recovery can't.
    can_wait = all(f.status == "unsupported" and controls[f.control].can_be_condition for f in gaps)
    due = (hearing.held_on + timedelta(days=30)).isoformat()
    conditions = [
        Condition(
            what=f"new evidence for {f.control} ({f.detail})",
            who=(owners.get(f.control) or ["nobody"])[0], by=due,
        )
        for f in gaps
        if can_wait
    ]  # fmt: skip
    verdict: Verdict = "ready" if not gaps else "ready with conditions" if can_wait else "not ready"
    return OptionResult(
        option=option.name, findings=findings, verdict=verdict, conditions=conditions,
        base_cost_cents=cost_range(hearing, option)["base"],
    )  # fmt: skip


def ask(hearing: Hearing, results: list[OptionResult], gaps: list[str]) -> list[str]:
    """Write questions from the gaps we actually found, never from a stock list."""
    questions: list[str] = []
    controls = {c.id: c for c in hearing.controls}
    for result in results:
        option = hearing.option(result.option)
        proof = {e.control: e for e in measure(hearing, option)}
        for f in result.findings:
            who, control = f"{result.option}, {f.control}", controls[f.control]
            ours = proof.get(f.control)
            if f.status == "unsupported":
                question = f"{who}: {f.detail}. "
                if f.code == "contradicted":
                    question += "Which of the two do we plan for?"
                elif ours:
                    question += f"We got {ours.value:g} {control.unit}. Which do we plan for?"
                else:
                    question += "Who can show us, and by when?"
                questions.append(question)
            elif f.status == "missed":
                questions.append(
                    f"{who}: {f.detail}. What would you change, and what would it cost?"
                )
            elif control.limit and f.value is not None and f.value >= 0.8 * control.limit:
                questions.append(f"{who}: {f.detail}. What happens on a day that's a bit worse?")
    questions += [f"Owners, {gap}. Who gets the call at 3 a.m.?" for gap in gaps]
    return questions


def decide(hearing: Hearing) -> Decision:
    results = [assess(hearing, option) for option in hearing.options]
    gaps = owner_gaps(hearing)
    rank = {"ready": 0, "ready with conditions": 1}
    fit = sorted(
        (r for r in results if r.verdict in rank),
        key=lambda r: (rank[r.verdict], r.base_cost_cents, r.option),
    )
    questions = ask(hearing, results, gaps)
    if not fit or gaps:
        reason = "no option proved every control" if not fit else "ownership has gaps"
        return Decision(
            title=hearing.title, outcome="not approved", chosen=None, reason=reason,
            options=results, owner_gaps=gaps, questions=questions,
        )  # fmt: skip
    best = fit[0]
    for other in hearing.options:
        turn = break_even(hearing, hearing.option(best.option), other)
        if other.name != best.option and turn:
            questions.append(
                f"{best.option}: at about {turn:,} requests a month, the cheaper choice between it "
                f"and {other.name} changes. When would you look again?"
            )
    reason = f"it proved the most, and costs {euros(best.base_cost_cents)} in a base month"
    return Decision(
        title=hearing.title, chosen=best.option, reason=reason, options=results, owner_gaps=gaps,
        outcome="approved with conditions" if best.conditions else "approved", questions=questions,
    )  # fmt: skip


def adr(hearing: Hearing, decision: Decision) -> str:
    """The record that lets somebody challenge the decision in a year."""
    lines = [f"# {decision.title}", "", f"Date: {hearing.held_on}", f"Status: {decision.outcome}"]
    lines += ["", "## Decision", ""]
    lines.append(f"We choose {decision.chosen}: {decision.reason}." if decision.chosen
                 else f"No option is approved: {decision.reason}.")  # fmt: skip
    for result in decision.options:
        lines += ["", f"## {result.option}: {result.verdict}", ""]
        lines += [hearing.option(result.option).idea, ""]
        lines += [f"- {f.control}: {f.status}, {f.detail}" for f in result.findings]
        lines += [f"- Condition: {c.what}, {c.who}, by {c.by}" for c in result.conditions]
    lines += ["", "## Open questions", ""]
    return "\n".join(lines + [f"- {q}" for q in decision.questions])
