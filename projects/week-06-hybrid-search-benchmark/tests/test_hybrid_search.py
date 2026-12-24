import asyncio
import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from w06_hybrid_search.__main__ import build, main
from w06_hybrid_search.corpus import Chunk, load_queries, make_chunks, training_queries, words
from w06_hybrid_search.engine import Engine, reciprocal_rank_fusion
from w06_hybrid_search.evaluate import Scores, compare, evaluate
from w06_hybrid_search.lexical import BM25
from w06_hybrid_search.packing import pack, token_estimate
from w06_hybrid_search.pipeline import EmbeddingService, embed_all, run_simulated

QUERIES = load_queries()
ENGINE = build()


def rank_of(text, relevant, method, engine=ENGINE):
    found = [engine.chunks[i].id for i in engine.search(text, method, 20)]
    return found.index(relevant) + 1 if relevant in found else None


def test_labels_are_valid_and_kept_apart_from_training():
    assert len(QUERIES) == 36 and len({q.text for q in QUERIES}) == 36
    assert {q.relevant for q in QUERIES} <= {c.id for c in make_chunks()}
    tested = {q.relevant.partition("#")[0] for q in QUERIES}
    trained = {q.relevant.partition("#")[0] for q in training_queries()}
    assert trained and not tested & trained


def test_bm25_matches_a_hand_calculation():
    index = BM25(["red fox", "red red dog", "blue bird sky tree"], k1=1.2, b=0.75)
    # "red" is in 2 of 3 texts, and the average length is 3.
    idf = math.log(1 + (3 - 2 + 0.5) / (2 + 0.5))
    first = idf * 1 * 2.2 / (1 + 1.2 * (0.25 + 0.75 * 2 / 3))
    second = idf * 2 * 2.2 / (2 + 1.2 * (0.25 + 0.75 * 3 / 3))
    assert index.scores("red").tolist() == pytest.approx([first, second, 0])


def test_repeating_a_word_helps_less_each_time():
    index = BM25(["cat x y z", "cat cat y z", "cat cat cat z", "dog x y z"])
    one, two, three, _ = index.scores("cat")
    assert 0 < three - two < two - one


def test_error_codes_stay_whole():
    assert words("Error A1-4010 on Ports") == ["error", "a1-4010", "port"]


def test_vectors_find_synonyms_that_keywords_miss():
    text, target = "Cirrus internet is sluggish and videos buffer", "cirrus/slow-speed#symptom"
    dense, keyword = rank_of(text, target, "dense"), rank_of(text, target, "bm25")
    assert dense and dense <= 5
    assert keyword is None or keyword > dense


def test_keywords_find_exact_codes_first():
    codes = [q for q in QUERIES if q.kind == "code"]
    assert evaluate(ENGINE, codes, "bm25").mrr == 1.0
    assert evaluate(ENGINE, codes, "dense").mrr < 1.0


def test_fusion_adds_reciprocal_ranks():
    # Item 7 is second twice: 2/62. Items 1 and 2 are first once: 1/61.
    assert reciprocal_rank_fusion([[1, 7], [2, 7]]) == [7, 1, 2]
    assert reciprocal_rank_fusion([[1, 7], [2, 7]], k=0) == [1, 2, 7]
    assert reciprocal_rank_fusion([[1], [2]], weights=[1, 3]) == [2, 1]


@given(st.lists(st.permutations(range(6)), min_size=1, max_size=4))
def test_fusion_keeps_every_item_once_and_ignores_list_order(lists):
    fused = reciprocal_rank_fusion(lists)
    assert sorted(fused) == list(range(6))
    assert fused == reciprocal_rank_fusion(lists[::-1])


def test_hybrid_can_be_worse_than_either_part():
    bm25, dense, hybrid = (evaluate(ENGINE, QUERIES, m) for m in ("bm25", "dense", "hybrid"))
    assert compare(bm25, hybrid).worse >= 1
    assert hybrid.mrr < dense.mrr


def test_context_separates_products_with_identical_paragraphs():
    bare = Engine(make_chunks(), contextual=False)
    text = "Breeze energy saving on a port"
    assert rank_of(text, "breeze/dead-port#fix", "bm25") == 1
    assert rank_of(text, "breeze/dead-port#fix", "bm25", bare) != 1
    assert evaluate(ENGINE, QUERIES, "bm25").mrr > evaluate(bare, QUERIES, "bm25").mrr


def test_reranker_only_reorders_what_was_retrieved():
    for q in QUERIES:
        fused = ENGINE.search(q.text, "hybrid", 20)
        assert sorted(ENGINE.search(q.text, "rerank", 20)) == sorted(fused)


def test_reranker_must_be_trained():
    with pytest.raises(RuntimeError, match="train the reranker"):
        Engine(make_chunks()).search("fan", "rerank")


def test_unknown_words_return_nothing_instead_of_a_random_chunk():
    for method in ("bm25", "dense", "hybrid", "rerank"):
        assert ENGINE.search("zyzzyva quokka", method) == []


def test_metrics_match_hand_calculation():
    scores = Scores([1, 2, None, 6])
    assert scores.recall_at_5 == 0.5
    assert scores.mrr == pytest.approx((1 + 1 / 2 + 0 + 1 / 6) / 4)


def test_paired_test_separates_a_steady_gain_from_noise():
    before = Scores([2] * 12)
    steady = compare(before, Scores([1] * 12))
    noise = compare(Scores([1, 2] * 6), Scores([2, 1] * 6))
    assert (steady.better, steady.worse) == (12, 0) and steady.p_value < 0.01
    assert (noise.better, noise.worse) == (6, 6) and noise.p_value > 0.3
    assert compare(before, before).p_value == 1
    with pytest.raises(ValueError, match="same queries"):
        compare(before, Scores([1]))


chunks = st.lists(
    st.builds(Chunk, st.just("a/b#c"), st.text("abc de", max_size=60), st.just("Title.")),
    max_size=8,
)


@given(chunks, st.integers(0, 80))
def test_packing_never_exceeds_the_budget(ranked, budget):
    packed = pack(ranked, budget)
    assert packed.tokens == token_estimate(packed.text) <= budget


def test_packing_skips_copies_and_keeps_rank_order():
    first = Chunk("a#fix", "Hold the button for ten seconds.", "Atlas.")
    copy = Chunk("b#fix", "Hold the button for ten seconds!", "Atlas.")
    other = Chunk("c#fix", "Replace the fan.", "Breeze.")
    assert [c.id for c in pack([first, copy, other], 100).chunks] == ["a#fix", "c#fix"]


def fake_service(**limits):
    return EmbeddingService(lambda texts: np.array([[float(t)] for t in texts]), **limits)


@settings(max_examples=30, deadline=None)
@given(st.integers(1, 60), st.integers(1, 9), st.integers(1, 3))
def test_pipeline_respects_limits_and_keeps_order(count, batch, parallel):
    service = fake_service()
    texts = [str(i) for i in range(count)]
    vectors, _ = run_simulated(embed_all(texts, service, batch=batch, parallel=parallel))
    assert vectors[:, 0].tolist() == list(range(count))
    assert service.refused == 0 and service.active == 0


def test_unlimited_client_fails_loudly():
    service = fake_service()
    with pytest.raises(RuntimeError, match="refused 4 times"):
        run_simulated(embed_all(["1"] * 200, service, parallel=100, per_second=1000))
    assert service.refused > 0 and service.active == 0


def test_a_refused_batch_is_retried():
    service = fake_service(per_second=2)
    vectors, seconds = run_simulated(embed_all(["1"] * 40, service, per_second=100))
    assert len(vectors) == 40 and service.refused > 0 and seconds > 1


def test_simulated_clock_skips_waiting_but_adds_it_up():
    async def nap():
        await asyncio.gather(asyncio.sleep(3600), asyncio.sleep(7200))
        return "done"

    assert run_simulated(nap()) == ("done", pytest.approx(7200))


def test_cli(capsys):
    assert main(["search", "BZ-5101", "--method", "bm25"]) == 0
    assert capsys.readouterr().out.startswith("breeze/no-wireless#symptom")
    assert main(["pipeline", "--per-second", "0"]) == 2
