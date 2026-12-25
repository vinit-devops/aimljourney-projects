import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from w35_ranking.__main__ import main
from w35_ranking.data import Item, Query, build, viewing_histories
from w35_ranking.experiments import candidate_recall, click_training, compare, gain, leakage
from w35_ranking.index import IvfIndex, clustered_vectors, sweep
from w35_ranking.metrics import ndcg_at, paired_interval, recall_at
from w35_ranking.ranking import Example, Lexical, diversify, features, fit, fuse, labelled_examples
from w35_ranking.recommend import Recommender, compare_recommenders
from w35_ranking.retrieve import Catalogue, top

DATA = build()
CATALOGUE = Catalogue(DATA.items)


def test_recall_and_ndcg_match_hand_calculation():
    assert recall_at([1, 2, 3], [2, 9], k=3) == 0.5
    assert recall_at([1, 2, 3], [3], k=2) == 0
    # Gains 3 and 1. Found in the wrong order: 1/log2(2) + 3/log2(3), ideal: 3 + 1/log2(3).
    expected = (1 + 3 / np.log2(3)) / (3 + 1 / np.log2(3))
    assert ndcg_at([5, 4], {4: 2, 5: 1}) == pytest.approx(expected)
    with pytest.raises(ValueError, match="no recall"):
        recall_at([1], [])


@given(st.permutations(range(8)), st.dictionaries(st.integers(0, 7), st.integers(1, 2), min_size=1))
def test_ndcg_stays_between_zero_and_one(order, grades):
    assert 0 <= ndcg_at(order, grades) <= 1 + 1e-9
    ideal = sorted(range(8), key=lambda i: -grades.get(i, 0))
    assert ndcg_at(ideal, grades) == pytest.approx(1)


def test_no_query_is_in_two_splits():
    ids = [{q.id for q in part} for part in (DATA.train, DATA.validation, DATA.test)]
    assert not ids[0] & ids[1] and not ids[0] & ids[2] and not ids[1] & ids[2]
    assert all(q.grades for part in (DATA.train, DATA.validation, DATA.test) for q in part)


def test_learned_ranker_beats_the_baseline_on_held_out_queries():
    rows = compare(DATA, CATALOGUE, DATA.test)
    mean, low, _ = gain(rows[0], rows[-1])
    assert mean > 0.05
    assert low > 0


def test_interval_spans_zero_when_nothing_changed():
    rng = np.random.default_rng(1)
    before, noise = rng.random(200), rng.normal(0, 0.1, 200)
    _, low, high = paired_interval(before.tolist(), (before + noise - noise.mean()).tolist())
    assert low < 0 < high


def test_second_stage_cannot_beat_the_candidates():
    ceiling = candidate_recall(CATALOGUE, DATA.test)
    learned = compare(DATA, CATALOGUE, DATA.test)[-1]
    assert np.mean(learned.recall) < ceiling < 1


def test_meaning_finds_items_without_a_shared_word():
    words = ["cook", "pasta"], ["cook", "noodles"], ["wire", "socket"], ["wire", "plug"]
    items = [Item(i, 0, 0, w[:1], w, 0.5) for i, w in enumerate(words)]
    small = Catalogue(items, dimensions=2)
    assert small.lexical(["pasta"])[1] == 0
    assert small.semantic(["pasta"])[1] > 0.9
    assert small.semantic(["pasta"])[2] == pytest.approx(0, abs=1e-9)


def test_unknown_words_do_not_crash_search():
    assert len(CATALOGUE.candidates(["never-seen"])) >= 50
    assert CATALOGUE.lexical(["never-seen"]).max() == 0


def test_click_feature_from_the_future_flatters_the_model():
    offline, live, clean = leakage(DATA, CATALOGUE)
    assert np.mean(offline.ndcg) > np.mean(live.ndcg) + 0.2
    assert np.mean(live.ndcg) < np.mean(clean.ndcg)


def test_clicks_teach_less_than_labels():
    raw, corrected, labels = click_training(DATA, CATALOGUE, steepness=2)
    assert np.mean(labels.ndcg) > np.mean(raw.ndcg) + 0.03
    assert np.mean(corrected.ndcg) > np.mean(raw.ndcg)


def test_pairwise_training_finds_the_useful_feature():
    rng = np.random.default_rng(3)
    table = rng.normal(size=(200, 2))
    model = fit([Example(table, (table[:, 1] > 0).astype(float), np.ones(200))], (Lexical(),))
    assert model.weights[1] > 5 * abs(model.weights[0])
    with pytest.raises(ValueError, match="at least one better"):
        fit([Example(table, np.zeros(200), np.ones(200))])


def test_plugin_with_a_bad_result_is_named():
    class Broken:
        name = "broken"

        def score(self, catalogue, query, candidates):
            return np.full(len(candidates), np.nan)

    query, candidates = DATA.train[0], np.arange(5)
    with pytest.raises(ValueError, match="broken must return one finite score"):
        features(CATALOGUE, query, candidates, [Broken()])


def test_new_plugin_changes_the_ranking():
    class Newest:
        name = "newest"

        def score(self, catalogue, query, candidates):
            return candidates.astype(float)

    examples = labelled_examples(CATALOGUE, DATA.train[:20], [Newest()])
    assert fit(examples, (Newest(),)).weights.shape == (1,)


def test_rank_fusion_prefers_agreement():
    assert fuse(np.array([1, 2, 3]), np.array([3, 4, 5]), k=1) == [3]


@given(st.integers(1, 40), st.integers(0, 20))
def test_probing_every_cluster_is_exact(clusters, seed):
    vectors = clustered_vectors(200, dimensions=8, seed=seed)
    index = IvfIndex.build(vectors, clusters, rounds=2)
    assert sum(len(ids) for ids in index.lists) == 200
    found, compared = index.search(vectors[0], 10, probes=clusters)
    assert found.tolist() == top(vectors @ vectors[0], 10).tolist()
    assert compared == 200 + clusters


def test_more_probes_buy_recall_with_work():
    rows = sweep(2000, 40, [1, 5, 40], queries=40)
    assert rows[0].recall < rows[1].recall < rows[2].recall == 1
    assert rows[0].compared < rows[1].compared < rows[2].compared


def test_viewed_together_beats_popular_and_variety_has_a_price():
    histories = viewing_histories(DATA.items)
    popular, related, varied = compare_recommenders(histories, DATA.items, CATALOGUE.vectors)
    assert related.recall > 2 * popular.recall
    assert varied.topics > related.topics
    assert varied.recall < related.recall


def test_recommender_handles_new_people_and_never_repeats_a_view():
    model = Recommender.fit([[0, 1], [0, 1], [2, 0]], items=5)
    assert model.related([], 3) == model.popular([], 3) == [0, 1, 2]
    assert 0 not in model.related([0], 4)
    assert model.related([0], 1) == [1]


def test_variety_drops_a_copy_but_keeps_the_best():
    vectors = np.array([[1.0, 0.0], [1.0, 0.0], [0.0, 1.0]])
    assert diversify([0, 1, 2], [1.0, 0.9, 0.5], vectors, 2, balance=1) == [0, 1]
    assert diversify([0, 1, 2], [1.0, 0.9, 0.5], vectors, 2, balance=0.5) == [0, 2]


@pytest.mark.parametrize("command", [["index", "--probes", "101"], ["clicks", "--steepness", "-1"]])
def test_command_line_rejects_impossible_values(command, capsys):
    assert main(command) == 2
    assert capsys.readouterr().err


def test_queries_and_items_come_from_the_same_seed():
    assert build(4).test == build(4).test
    assert build(4).test != build(5).test
    assert isinstance(DATA.test[0], Query)
