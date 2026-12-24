import json
import pickle

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from w04_open_weights import checkpoint as ck
from w04_open_weights.__main__ import (
    JARGON_TEST,
    JARGON_TRAIN,
    PLAIN_TEST,
    PLAIN_TRAIN,
    main,
    train_base,
)
from w04_open_weights.facts import (
    QUESTIONS,
    ask_model,
    ask_table,
    changed_hours,
    compare_facts,
    first_hours,
    memorise,
)
from w04_open_weights.model import (
    accuracy,
    adapted_logits,
    gradients,
    logits,
    merge,
    new_adapter,
    new_weights,
    train,
    train_adapter,
)
from w04_open_weights.quantize import (
    as_tensors,
    pack,
    quantize,
    quantize_all,
    restore,
    restore_all,
    unpack,
    weight_gigabytes,
)

BASE = train_base()
SOURCE = ck.Source("test-model", "CC0-1.0", "none", "unit test")


def test_training_beats_guessing_but_is_not_perfect():
    assert accuracy(new_weights(), PLAIN_TEST) < 0.35
    assert 0.8 < accuracy(BASE, PLAIN_TEST) < 0.95


def test_no_test_message_was_seen_in_training():
    assert not set(PLAIN_TRAIN.texts) & set(PLAIN_TEST.texts)
    assert not set(JARGON_TRAIN.texts) & set(JARGON_TEST.texts)
    assert min(len(PLAIN_TEST.texts), len(JARGON_TEST.texts)) > 500


def test_gradients_match_finite_differences():
    x, labels = PLAIN_TRAIN.inputs[:20], PLAIN_TRAIN.labels[:20]
    _, exact = gradients(BASE, x, labels)
    for name, matrix in BASE.items():
        spot = np.unravel_index(np.abs(exact[name]).argmax(), matrix.shape)
        losses = []
        for step in (1e-5, -1e-5):
            nudged = {k: v.copy() for k, v in BASE.items()}
            nudged[name][spot] += step
            losses.append(gradients(nudged, x, labels)[0])
        assert exact[name][spot] == pytest.approx((losses[0] - losses[1]) / 2e-5, rel=1e-4)


@given(st.integers(2, 8), st.lists(st.integers(0, 255), min_size=1, max_size=70))
def test_packing_loses_nothing(bits, numbers):
    values = np.array([n % 2**bits for n in numbers], dtype=np.uint8)
    packed = pack(values, bits)
    assert len(packed) == -(-len(values) * bits // 8)
    assert unpack(packed, bits, len(values)).tolist() == values.tolist()


@settings(max_examples=40)
@given(st.integers(2, 8), st.integers(1, 40), st.integers(0, 1000))
def test_rounding_error_is_at_most_half_a_step(bits, block, seed):
    matrix = np.random.default_rng(seed).normal(size=(7, 9))
    q = quantize(matrix, bits, block)
    half_step = np.repeat(q.scales, block)[: matrix.size].reshape(matrix.shape) / 2
    assert np.all(np.abs(restore(q) - matrix) <= half_step + 1e-6)


def test_fewer_bits_mean_smaller_files_and_more_error(tmp_path):
    sizes, errors = [], []
    for bits in (8, 4, 2):
        layers = quantize_all(BASE, bits)
        sizes.append(ck.save_tensors(tmp_path / f"{bits}.safetensors", as_tensors(layers)))
        small = restore_all(layers)
        errors.append(max(np.abs(small[k] - BASE[k]).mean() for k in BASE))
    assert sizes == sorted(sizes, reverse=True) and errors == sorted(errors)
    full = ck.save_tensors(tmp_path / "full.safetensors", BASE)
    assert sizes[0] < 0.3 * full and sizes[1] < 0.17 * full


def test_int8_keeps_the_answers_and_int2_does_not():
    before = logits(BASE, PLAIN_TEST.inputs).argmax(1)
    same = [
        (
            logits(restore_all(quantize_all(BASE, bits)), PLAIN_TEST.inputs).argmax(1) == before
        ).mean()
        for bits in (8, 2)
    ]
    assert same[0] > 0.99 and same[1] < 0.96


def test_memory_estimate_is_parameters_times_bits():
    assert weight_gigabytes(8e9, 4) == 4.0


def test_new_adapter_changes_nothing():
    adapter = new_adapter(BASE, 4)
    x = PLAIN_TEST.inputs
    np.testing.assert_array_equal(adapted_logits(BASE, adapter, x), logits(BASE, x))


def test_adapter_learns_with_a_frozen_base_and_merges_exactly():
    before = {k: v.copy() for k, v in BASE.items()}
    adapter = train_adapter(BASE, JARGON_TRAIN, rank=4)
    for name in BASE:
        np.testing.assert_array_equal(before[name], BASE[name])
    # rank x (inputs + outputs) for each layer
    assert adapter.parameters == 4 * (1024 + 48) + 4 * (48 + 6)
    x = JARGON_TEST.inputs
    np.testing.assert_allclose(
        adapted_logits(BASE, adapter, x), logits(merge(BASE, adapter), x), atol=1e-9
    )
    assert accuracy(merge(BASE, adapter), JARGON_TEST) > accuracy(BASE, JARGON_TEST) + 0.4


def test_adapting_to_jargon_damages_plain_messages():
    merged = merge(BASE, train_adapter(BASE, JARGON_TRAIN, rank=4))
    assert accuracy(merged, PLAIN_TEST) < accuracy(BASE, PLAIN_TEST) - 0.1


@pytest.mark.parametrize("rank", [0, 7])
def test_impossible_rank_is_refused(rank):
    with pytest.raises(ValueError, match="rank"):
        new_adapter(BASE, rank)


def approved_folder(tmp_path):
    ck.save_tensors(tmp_path / "model.safetensors", BASE)
    return ck.write_manifest(tmp_path, SOURCE)


def test_saved_weights_load_back(tmp_path):
    approved = approved_folder(tmp_path)
    assert ck.verify(tmp_path, approved)["license"] == "CC0-1.0"
    loaded = ck.load_tensors(tmp_path / "model.safetensors")
    np.testing.assert_array_equal(loaded["hidden"], BASE["hidden"].astype(np.float32))


def test_any_changed_byte_is_refused(tmp_path):
    approved = approved_folder(tmp_path)
    path = tmp_path / "model.safetensors"
    original = path.read_bytes()
    for position in (0, 60, len(original) - 1):
        changed = bytearray(original)
        changed[position] ^= 1
        path.write_bytes(bytes(changed))
        with pytest.raises(ck.CheckpointError, match="contents changed"):
            ck.verify(tmp_path, approved)


def test_replacing_the_manifest_too_is_caught_by_the_separate_digest(tmp_path):
    approved = approved_folder(tmp_path)
    ck.save_tensors(tmp_path / "model.safetensors", new_weights())
    replacement = ck.write_manifest(tmp_path, SOURCE)
    assert ck.verify(tmp_path, replacement)  # Self-consistent, so the files alone look fine.
    with pytest.raises(ck.CheckpointError, match="not the one that was approved"):
        ck.verify(tmp_path, approved)


class Hostile:
    """Unpickling this would create a file. The test proves that never happens."""

    def __init__(self, target):
        self.target = target

    def __reduce__(self):
        return (open, (str(self.target), "w"))


@pytest.mark.parametrize("name", ["weights.pkl", "weights.PT"])
def test_pickle_is_refused_even_when_the_manifest_lists_it(tmp_path, name):
    folder, marker = tmp_path / "model", tmp_path / "it-ran"
    folder.mkdir()
    (folder / name).write_bytes(pickle.dumps(Hostile(marker)))
    approved = ck.write_manifest(folder, SOURCE)
    with pytest.raises(ck.CheckpointError, match="can run code"):
        ck.verify(folder, approved)
    assert not marker.exists()


def test_a_renamed_pickle_is_parsed_as_data_and_rejected(tmp_path):
    marker, path = tmp_path / "it-ran", tmp_path / "model.safetensors"
    path.write_bytes(pickle.dumps(Hostile(marker)))
    with pytest.raises(ck.CheckpointError):
        ck.load_tensors(path)
    assert not marker.exists()


def test_extra_file_is_refused(tmp_path):
    approved = approved_folder(tmp_path)
    (tmp_path / "notes.txt").write_text("harmless?")
    with pytest.raises(ck.CheckpointError, match=r"notes\.txt"):
        ck.verify(tmp_path, approved)


@pytest.mark.parametrize(
    "info",
    [
        {"dtype": "F32", "shape": [4], "data_offsets": [0, 9999]},
        {"dtype": "F32", "shape": [4], "data_offsets": [-4, 12]},
        {"dtype": "F64", "shape": [1], "data_offsets": [0, 8]},
        {"dtype": "F32"},
        "not an object",
    ],
)
def test_lying_headers_are_refused(tmp_path, info):
    head = json.dumps({"w": info}).encode()
    path = tmp_path / "model.safetensors"
    path.write_bytes(len(head).to_bytes(8, "little") + head + bytes(16))
    with pytest.raises(ck.CheckpointError):
        ck.load_tensors(path)


@given(st.binary(max_size=60))
def test_random_bytes_never_escape_the_error_type(tmp_path_factory, data):
    path = tmp_path_factory.mktemp("fuzz") / "model.safetensors"
    path.write_bytes(data)
    try:
        ck.load_tensors(path)
    except ck.CheckpointError:
        pass


def test_memorised_facts_go_stale_and_a_lookup_does_not():
    result = compare_facts(8)
    before, after = result["before the change"], result["after the change"]
    assert after["fine-tuned"].correct <= before["fine-tuned"].correct - 5
    assert after["lookup"].wrong == 0
    assert after["trained again"].correct > after["fine-tuned"].correct


def test_model_knows_every_trained_wording_yet_misses_some_new_ones():
    hours = first_hours()
    model = memorise(hours)
    trained = [ask_model(model, q.format(d)) == h for d, h in hours.items() for q in QUESTIONS]
    assert all(trained)
    assert compare_facts(0)["before the change"]["fine-tuned"].wrong > 3


def test_lookup_admits_what_it_cannot_find():
    hours = changed_hours(first_hours(), 0)
    assert ask_table(hours, "how late is Zennor open") == 17
    assert ask_table(hours, "how late is Zenn open") is None


def test_full_fine_tune_trains_every_number():
    tuned = train(BASE, JARGON_TRAIN)
    assert accuracy(tuned, JARGON_TEST) > accuracy(BASE, JARGON_TEST) + 0.4


def test_cli_reports_bad_settings(capsys):
    assert main(["quantize", "--bits", "1"]) == 2
    assert main(["lora", "--ranks", "99"]) == 2
    assert "bits must be between 2 and 8" in capsys.readouterr().err
