from dataclasses import replace
from statistics import fmean

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
from w08_rag_eval.__main__ import main
from w08_rag_eval.answer import write_answer
from w08_rag_eval.dataset import (
    Case,
    CorrectionError,
    apply_corrections,
    load_corrections,
    load_dataset,
    load_passages,
)
from w08_rag_eval.experiment import Config, Lab, changed_cases, compare, diagnose, summarize
from w08_rag_eval.grader import load_claims, support, supported
from w08_rag_eval.metrics import (
    agreement,
    all_found_at_k,
    ndcg_at_k,
    recall_at_k,
    reciprocal_rank,
)
from w08_rag_eval.retrieve import GraphRetriever, VectorRetriever, extract_names, rank

V1 = load_dataset()
PASSAGES = load_passages()


@pytest.fixture(scope="module")
def lab() -> Lab:
    return Lab(PASSAGES)


@pytest.fixture(scope="module")
def runs(lab):
    return dict(zip(("vector", "graph"), compare(lab, V1, 4, "copy"), strict=True))


def test_dataset_is_large_enough_and_points_at_real_passages():
    assert len(V1.cases) >= 50
    assert all(e in PASSAGES for c in V1.cases for e in c.evidence)
    # Labels known to be wrong in version 1 are fixed in version 2, so check the answers there.
    for case in apply_corrections(V1, load_corrections()).cases:
        if case.answer:
            text = " ".join(PASSAGES[e] for e in case.evidence)
            assert case.answer in text, case.id


def test_rewordings_stay_on_one_side_of_the_split():
    sides: dict[str, set[str]] = {}
    for case in V1.cases:
        sides.setdefault(case.family, set()).add(case.split)
    assert all(len(s) == 1 for s in sides.values())
    assert any(sum(c.family == f for c in V1.cases) > 1 for f in sides)


def test_label_that_contradicts_its_kind_is_rejected():
    with pytest.raises(ValidationError):
        Case(id="x", family="x", kind="unanswerable", question="?", answer="yes", evidence=[])
    with pytest.raises(ValidationError):
        Case(id="x", family="x", kind="multi_hop", question="?", answer="yes", evidence=["a"])


def test_corrections_make_a_new_version_and_leave_the_old_one_alone():
    before = V1.digest
    v2 = apply_corrections(V1, load_corrections())
    assert (v2.version, v2.parent, V1.digest) == (2, before, before)
    ids = {c.id for c in v2.cases}
    assert "q28" not in ids
    assert "q61" in ids
    old = {c.id: c.split for c in V1.cases}
    assert all(c.split == old[c.id] for c in v2.cases if c.id in old)


def test_stale_conflicting_and_invalid_corrections_are_refused():
    first, *_ = load_corrections()
    with pytest.raises(CorrectionError, match="changed after"):
        apply_corrections(V1, [first.model_copy(update={"digest": "0" * 12})])
    with pytest.raises(CorrectionError, match="two corrections"):
        apply_corrections(V1, [first, first])
    with pytest.raises(CorrectionError, match="decide the split"):
        apply_corrections(V1, [first.model_copy(update={"changes": {"family": "other"}})])
    with pytest.raises(ValidationError):
        apply_corrections(V1, [first.model_copy(update={"changes": {"evidence": []}})])


def test_metrics_match_hand_calculation():
    ranked = ["a", "x", "b", "y"]
    assert recall_at_k(ranked, ["a", "b"], 2) == 0.5
    assert all_found_at_k(ranked, ["a", "b"], 2) == 0
    assert all_found_at_k(ranked, ["a", "b"], 3) == 1
    assert reciprocal_rank(ranked, ["b"]) == pytest.approx(1 / 3)
    assert reciprocal_rank(ranked, ["z"]) == 0
    # Gains 1 and 1/log2(4), against an ideal of 1 and 1/log2(3).
    assert ndcg_at_k(ranked, ["a", "b"], 3) == pytest.approx(1.5 / 1.6309297535)
    with pytest.raises(ValueError):
        recall_at_k(ranked, [], 2)


ORDERS = st.permutations(list("abcdefgh"))
NEEDED = st.sets(st.sampled_from("abcdefgh"), min_size=1).map(sorted)


@given(ORDERS, NEEDED, st.integers(1, 7))
def test_looking_deeper_never_lowers_recall(ranked, needed, k):
    assert recall_at_k(ranked, needed, k) <= recall_at_k(ranked, needed, k + 1)
    assert 0 <= ndcg_at_k(ranked, needed, k) <= 1 + 1e-9


@given(NEEDED, st.integers(1, 8))
def test_perfect_order_scores_one(needed, k):
    ranked = needed + [x for x in "abcdefgh" if x not in needed]
    assert ndcg_at_k(ranked, needed, k) == pytest.approx(1)
    assert reciprocal_rank(ranked, needed) == 1


def test_kappa_matches_a_known_example():
    # 20 both yes, 15 both no, 5 and 10 split: observed 0.7, expected by chance 0.5.
    human = [True] * 25 + [False] * 25
    grader = [True] * 20 + [False] * 5 + [True] * 10 + [False] * 15
    result = agreement(human, grader)
    assert result.accuracy == pytest.approx(0.7)
    assert result.kappa == pytest.approx(0.4)
    assert result.missed_unsupported == pytest.approx(0.4)


def test_graph_reaches_a_passage_that_shares_no_words_with_the_question():
    passages = {
        "robot": "The Dray robot uses the Gripper G4.",
        "part": "The Gripper G4 is supplied by Hallam Parts.",
        "supplier": "Hallam Parts ships on Friday.",
        "noise": "The canteen serves robot shaped cakes.",
        "other": "Meetings with Oona run long.",
    }
    question = "Dray robot delivery"
    base = VectorRetriever(passages)
    assert base.scores(question)["part"] < base.scores(question)["noise"]
    graph = GraphRetriever(passages, base, graph_weight=0.8)
    assert graph.linked_names(question) == ["Dray"]
    scores = graph.scores(question)
    assert scores["part"] > scores["noise"]


def test_sentence_starts_are_not_taken_for_names():
    names = extract_names(
        {"a": "Receipts are due. We ask Mara.", "b": "Mara approves Receipt forms."}
    )
    assert names["a"] == ["Mara"]


def test_graph_helps_multi_hop_and_costs_first_place_rank(runs):
    vector, graph = (summarize(runs[n][1], 4) for n in ("vector", "graph"))
    assert graph.all_found > vector.all_found
    assert graph.mrr < vector.mrr
    gained, _ = changed_cases(runs["vector"][1], runs["graph"][1])
    kinds = {c.id: c.kind for c in V1.cases}
    assert {kinds[i] for i in gained} == {"multi_hop"}


def test_settings_are_chosen_without_seeing_test_cases(lab):
    config = Config("vector+graph", graph_weight=0.5)
    tuned = lab.tune(config, V1.select("dev"))
    scores = {}
    for w in (0.2, 0.4, 0.6, 0.8):
        results = lab.run(replace(tuned, graph_weight=w), V1.select("dev"))
        scores[w] = sum(r.correct for r in results)
    assert scores[tuned.graph_weight] == max(scores.values())


def test_grounded_is_not_the_same_as_correct(lab):
    results = lab.run(Config("vector"), V1.select("test"))
    summary = summarize(results, 4)
    assert summary.faithful == 1.0  # every claim is a quotation
    assert summary.correct < 1.0


def test_graph_advantage_depends_on_how_many_passages_are_kept(lab):
    """Two passages: the walk pushes near neighbours above the answer. Eight: both find it all."""
    chains = [c for c in V1.select("test") if c.kind == "multi_hop"]

    def correct(k: int, weight: float) -> float:
        return fmean(r.correct for r in lab.run(Config("x", weight, k=k), chains))

    assert correct(2, 0.4) < correct(2, 0.0)
    assert correct(4, 0.4) > correct(4, 0.0)
    assert correct(8, 0.4) == correct(8, 0.0) == 1.0


def test_careless_writer_is_caught_by_the_number_check(lab):
    context = {"a": "It opens at noon.", "b": "It has 6 nodes."}
    claims = write_answer("How many nodes?", context, "careless")
    assert claims[1] == "It has 7 nodes."
    assert not supported(claims[1], context.values())
    results = lab.run(Config("vector", writer="careless"), V1.select("test"))
    faithful = summarize(results, 4).faithful
    assert faithful is not None
    assert faithful < 1.0


def test_grader_disagrees_with_people_in_known_ways():
    wrong = {
        c.trap
        for c in load_claims()
        if supported(c.claim, [PASSAGES[e] for e in c.evidence]) != c.human
    }
    assert {"paraphrase", "negation", "swap"} <= wrong
    assert "plain" not in wrong


def test_grader_handles_empty_and_numeric_edges():
    assert support("", ["Anything."]) == 0
    assert support("Costs 5 euros.", []) == 0
    assert support("Pads last 25 hours.", ["Pads last 250 hours."]) == 0


def test_diagnosis_names_the_first_stage_that_failed(lab):
    result = lab.run(Config("vector"), [c for c in V1.cases if c.id == "q31"])[0]
    wrong = replace(result, claims=["The office is closed."])
    assert diagnose(result, 4) == "correct"
    assert diagnose(wrong, 4) == "evidence retrieved, wrong sentence quoted"
    missing = replace(wrong, ranked=["leave-policy", *result.ranked])
    assert diagnose(missing, 1) == "evidence not retrieved"
    assert diagnose(replace(result, claims=[]), 4) == "declined, but an answer exists"


def test_a_label_fix_changes_the_score_of_an_unchanged_system(lab, runs):
    v2 = apply_corrections(V1, load_corrections())
    changes = {}
    for name, (config, results) in runs.items():
        after = lab.run(config, v2.select("test"))
        changes[name] = summarize(after, 4).correct - summarize(results, 4).correct
    assert changes["vector"] < 0 < changes["graph"]


def test_comparing_runs_over_different_cases_is_refused(lab):
    a = lab.run(Config("vector"), V1.cases[:2])
    with pytest.raises(ValueError):
        changed_cases(a, lab.run(Config("vector"), V1.cases[1:3]))


def test_ties_are_broken_by_id_so_runs_repeat():
    assert rank({"b": 1.0, "a": 1.0, "c": 2.0}, 2) == ["c", "a"]


def test_command_line_reports_an_unknown_case(capsys):
    assert main(["explain", "q99"]) == 2
    assert "no case" in capsys.readouterr().err
