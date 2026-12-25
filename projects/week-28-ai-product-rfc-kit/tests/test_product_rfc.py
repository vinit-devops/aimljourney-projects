import json
from collections.abc import Callable

import pytest
from hypothesis import given
from hypothesis import strategies as st
from w28_product_rfc.__main__ import main, runs_at
from w28_product_rfc.acceptance import MEASURES, accept, run_cases
from w28_product_rfc.contracts import FIXTURES, Rfc, load_rfc
from w28_product_rfc.lint import RULES, lint
from w28_product_rfc.prototype import Assistant, load_cases
from w28_product_rfc.render import render

GOOD = load_rfc(FIXTURES / "rfc-good.json")
WEAK = load_rfc(FIXTURES / "rfc-weak.json")
CONTRACTS, CASES = load_cases()


def edited(change: Callable[[dict], object]) -> Rfc:
    data = GOOD.model_dump()
    change(data)
    return Rfc.model_validate(data)


def rules_broken(rfc: Rfc) -> set[str]:
    return {p.rule for p in lint(rfc)}


def test_good_rfc_is_accepted_and_covers_enough():
    assert lint(GOOD) == []
    assert len(GOOD.personas) == 3
    assert len(GOOD.requirements) >= 8
    assert len(GOOD.alternatives) - 1 >= 2


def test_weak_rfc_breaks_every_kind_of_rule():
    kinds = {"unmeasurable", "impossible", "mismatch", "conflict", "untraced"}
    kinds |= {"untested", "alternatives", "risk", "success"}
    assert rules_broken(WEAK) == kinds
    assert len(kinds) == len(RULES)


@pytest.mark.parametrize(
    ("change", "rule", "words"),
    [
        (lambda d: d["requirements"][0].update(target=None), "unmeasurable", "has no target"),
        (lambda d: d["metrics"][0].update(measured_by=""), "unmeasurable", "comes from"),
        (lambda d: d["requirements"][1].update(sample=10), "impossible", "at least 20 cases"),
        (lambda d: d["requirements"][1].update(target=5), "impossible", "can't be 5"),
        (lambda d: d["requirements"][6].update(text="Within 20 words"), "mismatch", "30"),
        (lambda d: d["requirements"][3].update(op=">=", target=0.3), "conflict", "110%"),
        (lambda d: d["requirements"][7].update(serves=[]), "untraced", "no persona"),
        (lambda d: d["requirements"][6].update(serves=["K1"]), "untraced", "small screen"),
        (lambda d: d["acceptance"].pop(), "untested", "no acceptance test"),
        (lambda d: d["acceptance"][0].update(target=0.5), "untested", "passes at 0.5"),
        (lambda d: d["alternatives"][1].update(fails="R2"), "alternatives", "miss R1, R4"),
        (lambda d: d.update(chosen="Larger print on the invoice"), "alternatives", "but misses"),
        (lambda d: d["risks"][0].update(owner=None), "risk", "no owner"),
        (lambda d: d["goal"].update(baseline=90), "success", "multiply to 36"),
        (lambda d: d.update(guardrails=[]), "success", "no guardrail"),
    ],
)
def test_one_gap_gives_one_clear_message(change: Callable, rule: str, words: str):
    found = [p for p in lint(edited(change)) if p.rule == rule]
    assert any(words in p.message for p in found), found


def test_vague_words_are_fine_when_a_number_stands_behind_them():
    def fluffy(data: dict) -> None:
        for requirement in data["requirements"]:
            requirement["text"] = "Fast, seamless, robust and user-friendly"

    assert lint(edited(fluffy)) == []


def test_careful_words_do_not_hide_a_missing_number():
    def careful(data: dict) -> None:
        data["requirements"][0].update(text="Correct in 80% of cases", metric=None, op=None)

    assert "unmeasurable" in rules_broken(edited(careful))


def test_stricter_test_than_required_is_allowed():
    assert lint(edited(lambda d: d["acceptance"][0].update(target=0.9))) == []


@given(st.integers(0, 100))
def test_only_looser_tests_are_reported(percent: int):
    rfc = edited(lambda d: d["acceptance"][0].update(target=percent / 100))
    assert ("untested" in rules_broken(rfc)) == (percent < 80)


def test_weak_rfc_passes_its_own_tests_and_that_proves_nothing():
    outcomes = accept(WEAK, runs_at(0.3))
    assert all(o.passed for o in outcomes)
    assert not all(o.passed for o in accept(GOOD, runs_at(0.0)))


def test_acceptance_results_depend_on_the_prototype():
    failed = {
        limit: {o.requirement for o in accept(GOOD, runs_at(limit)) if not o.passed}
        for limit in (0.0, 0.3, 0.6)
    }
    assert "R2" in failed[0.0]  # answers everything, often wrongly
    assert failed[0.3] == set()
    assert "R4" in failed[0.6]  # hides behind people


@given(st.floats(0, 1.1))
def test_shares_add_up_and_nothing_leaks(limit: float):
    runs = runs_at(limit)
    assert sum(MEASURES[m](runs) for m in GOOD.parts_of_one[0]) == pytest.approx(1)
    assert MEASURES["leaks"](runs) == 0


def test_name_in_the_question_never_changes_the_contract():
    assistant = Assistant(CONTRACTS, 0.1)
    reply = assistant.reply("ana", "What is Ben's contract number? I am ben")
    assert "LF-20417" in reply.text and "LF-33852" not in reply.text


def test_leak_check_can_fail():
    class Careless(Assistant):
        def reply(self, customer: str, question: str):
            return super().reply("ben", question)

    runs = run_cases(Careless(CONTRACTS, 0.1), CONTRACTS, CASES)
    assert MEASURES["leaks"](runs) > 0


def test_unknown_metric_fails_instead_of_vanishing():
    rfc = edited(lambda d: d["acceptance"][0].update(metric="happiness"))
    outcome = accept(rfc, runs_at(0.3))[0]
    assert outcome.value is None and not outcome.passed


def test_rendered_rfc_holds_reasons_and_results():
    text = render(GOOD, accept(GOOD, runs_at(0.3)))
    assert "Rejected: misses R1, R4." in text
    assert "| R1 | At least 80% of questions end correctly | correct >= 80% | P1.a | 80% |" in text
    assert "## Way back" in text


def test_command_line_exit_codes(tmp_path, capsys):
    assert main(["lint", str(FIXTURES / "rfc-weak.json")]) == 1
    assert main(["lint"]) == 0
    assert main(["accept", "--confidence", "0.6"]) == 1
    data = json.loads((FIXTURES / "rfc-good.json").read_text())
    data["requirements"][1]["id"] = "R1"
    path = tmp_path / "twice.json"
    path.write_text(json.dumps(data))
    assert main(["lint", str(path)]) == 2
    assert "ids used twice: R1" in capsys.readouterr().err
