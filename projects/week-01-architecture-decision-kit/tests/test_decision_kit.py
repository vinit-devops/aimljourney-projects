import json

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
from w01_decision_kit.__main__ import main
from w01_decision_kit.contracts import Brief, Decision, load_assumptions, load_brief, load_questions
from w01_decision_kit.decide import check, decide, sensitivity
from w01_decision_kit.documents import adr, c4_container
from w01_decision_kit.patterns import AGENT, DIRECT, PATTERNS, RAG
from w01_decision_kit.simulate import measure, percentile, question_cost

BRIEF = load_brief()
QUESTIONS = load_questions()
ASSUMPTIONS = load_assumptions()


def with_constraint(**changes: float) -> Brief:
    constraints = BRIEF.constraints.model_copy(update=changes)
    return BRIEF.model_copy(update={"constraints": constraints})


def test_agent_is_chosen_for_the_full_scope():
    decision = decide(BRIEF, QUESTIONS, ASSUMPTIONS)
    assert decision.chosen == "agent"
    failed = {
        e.measurement.pattern: {r.requirement for r in e.requirements if not r.passed}
        for e in decision.evaluations
    }
    assert failed == {
        "direct": {"Success rate", "Weakest question type", "Answers with a source"},
        "rag": {"Success rate", "Weakest question type"},
        "agent": set(),
    }


def test_simpler_pattern_wins_when_scope_shrinks():
    documents = [q for q in QUESTIONS if q.need in ("general", "policy")]
    decision = decide(BRIEF, documents, ASSUMPTIONS)
    passing = [e.measurement.pattern for e in decision.evaluations if e.passed]
    assert passing == ["rag", "agent"]
    assert decision.chosen == "rag"


def test_no_choice_is_reported_with_the_closest_miss():
    decision = decide(with_constraint(max_p95_seconds=6.0), QUESTIONS, ASSUMPTIONS)
    assert decision.chosen is None
    assert "Closest: agent, which misses: p95 latency" in decision.reason


def test_average_can_hide_a_failing_question_type():
    mostly_policy = [q for q in QUESTIONS if q.need == "policy"] * 9
    mostly_policy += [q for q in QUESTIONS if q.need == "account"][:5]
    m = measure(RAG, mostly_policy, BRIEF, ASSUMPTIONS)
    results = {r.requirement: r.passed for r in check(m, BRIEF)}
    assert results["Success rate"]
    assert not results["Weakest question type"]


def test_cost_is_tokens_times_price():
    # 400 input tokens at $1 and 180 output tokens at $5 per million.
    assert question_cost(DIRECT, "general", ASSUMPTIONS) == pytest.approx(0.0013)


def test_agent_input_grows_because_history_is_resent():
    inputs = [s.input_tokens for s in AGENT.steps["multi_step"]]
    assert inputs == sorted(inputs) and len(set(inputs)) == 5


def test_every_brief_is_checked_against_eight_requirements():
    m = measure(DIRECT, QUESTIONS, BRIEF, ASSUMPTIONS)
    assert len({r.requirement for r in check(m, BRIEF)}) == 8


@given(st.lists(st.floats(0, 1e6), min_size=1), st.floats(0.1, 100))
def test_percentile_covers_the_requested_share(values, q):
    result = percentile(values, q)
    assert result in values
    assert sum(v <= result for v in values) / len(values) >= q / 100 - 1e-9


def test_measuring_nothing_is_an_error():
    with pytest.raises(ValueError, match="without questions"):
        measure(DIRECT, [], BRIEF, ASSUMPTIONS)


def test_misspelled_constraint_is_rejected():
    data = BRIEF.model_dump()
    data["constraints"]["max_p95_secnds"] = data["constraints"].pop("max_p95_seconds")
    with pytest.raises(ValidationError, match="max_p95_secnds"):
        Brief.model_validate(data)


def test_report_contract_keeps_its_published_fields():
    schema = Decision.model_json_schema()
    assert set(schema["required"]) == {"product", "chosen", "reason", "evaluations"}
    assert schema["properties"]["schema_version"]["const"] == 1
    decision = decide(BRIEF, QUESTIONS, ASSUMPTIONS)
    assert Decision.model_validate_json(decision.model_dump_json()) == decision


def test_adr_records_rejected_options_and_reasons():
    text = adr(BRIEF, decide(BRIEF, QUESTIONS, ASSUMPTIONS))
    assert "Retrieval, then one model call: success rate is 65%, target >= 80%" in text
    assert "Agent with read-only tools: meets every requirement" in text


@pytest.mark.parametrize("pattern", PATTERNS, ids=lambda p: p.name)
def test_c4_diagram_shows_every_component_and_the_system_boundary(pattern):
    text = c4_container(BRIEF, pattern.name)
    inside = text[text.index("subgraph") : text.index("\n  end")]
    for component in pattern.components:
        assert component in text
    assert "Managed model" not in inside


def test_sensitivity_changes_one_thing_at_a_time():
    rows = {r.change: r.chosen for r in sensitivity(BRIEF, QUESTIONS, ASSUMPTIONS)}
    assert rows["Baseline"] == "agent"
    assert rows["Drop account and multi-step questions"] == "rag"
    assert rows["Require p95 under 6 s"] == "none"


def test_cli_rejects_a_broken_brief(tmp_path, capsys):
    path = tmp_path / "brief.json"
    path.write_text(json.dumps({"product": "x"}))
    assert main(["demo", "--brief", str(path)]) == 2
    assert "Cannot use this brief" in capsys.readouterr().err
