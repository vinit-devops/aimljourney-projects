import json
import random
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from w36_content_pipeline.__main__ import NOTES, main
from w36_content_pipeline.crdt import Replica, by_position
from w36_content_pipeline.evaluate import distance, error_rates, sweep
from w36_content_pipeline.media import RATE, draw, goertzel, play, read_audio, read_image
from w36_content_pipeline.pipeline import MAX_ATTEMPTS, Conflict, Pipeline
from w36_content_pipeline.storage import FolderBlobs, MemoryBlobs

PROJECT = Path(__file__).parent.parent  # Lets a child process import the package.

SYMBOLS = st.text(alphabet="ABCXYZ0189-. ", min_size=1, max_size=8)


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture(params=["memory", "folder"])
def blobs(request, tmp_path):
    return MemoryBlobs() if request.param == "memory" else FolderBlobs(tmp_path / "blobs")


@pytest.fixture
def pipeline(blobs, clock):
    made = Pipeline(":memory:", blobs, clock)
    yield made
    made.db.close()


@settings(max_examples=60, deadline=None)
@given(
    seed=st.integers(0, 10_000),
    steps=st.lists(st.tuples(st.integers(0, 2), st.floats(0, 1), st.booleans()), max_size=30),
)
def test_replicas_converge_for_any_order_and_repetition(seed, steps):
    rng = random.Random(seed)
    replicas = [Replica(name) for name in "abc"]
    sent = []
    for who, where, remove in steps:
        writer = replicas[who]
        size = len(writer.text)
        if remove and size:
            sent += writer.delete(int(where * (size - 1)))
        else:
            sent += writer.insert(int(where * size), rng.choice("xyz") * rng.randint(1, 3))
        if rng.random() < 0.3:  # Some edits arrive while people are still typing.
            replicas[rng.randrange(3)].receive(rng.sample(sent, min(2, len(sent))))
    for replica in replicas:
        delivery = sent + rng.sample(sent, len(sent) // 2)
        rng.shuffle(delivery)
        replica.receive(delivery)
        assert replica.waiting == []
    assert len({replica.text for replica in replicas}) == 1


def test_words_typed_at_the_same_place_are_not_mixed():
    a, b = Replica("a"), Replica("b")
    b.receive([*a.insert(0, "[]")])
    from_a, from_b = a.insert(1, "red"), b.insert(1, "blue")
    a.receive([*from_b])
    b.receive([*from_a])
    assert a.text == b.text
    assert a.text in ("[redblue]", "[bluered]")


def test_typing_after_a_character_someone_deleted_is_kept():
    a, b = Replica("a"), Replica("b")
    b.receive([*a.insert(0, "cat")])
    gone, typed = a.delete(2), b.insert(3, "s")
    a.receive([*typed])
    b.receive([*gone])
    assert a.text == b.text == "cas"


def test_edits_wait_for_the_character_they_depend_on():
    a, b = Replica("a"), Replica("b")
    first, second = a.insert(0, "xy")
    b.receive([second])
    assert (b.text, len(b.waiting)) == ("", 1)
    b.receive([first])
    assert (b.text, len(b.waiting)) == ("xy", 0)


def test_positions_alone_diverge():
    edits = [(0, "OLD "), (4, " LEAKS")]
    assert by_position("PUMP", edits) != by_position("PUMP", edits[::-1])


@given(text=SYMBOLS, seed=st.integers(0, 50))
@settings(max_examples=25, deadline=None)
def test_quiet_media_can_be_read_back_exactly(text, seed):
    assert read_image(draw(text, 0.05, seed)).text == text
    assert read_audio(play(text, 0.2, seed)).text == text


def test_more_noise_means_more_errors_and_less_confidence():
    texts = json.loads(NOTES.read_text())
    for rows in (
        sweep(texts["image"], "image", [0.1, 0.4, 0.6], copies=4),
        sweep(texts["audio"], "audio", [0.5, 3, 5], copies=4),
    ):
        characters = [row.errors.characters for row in rows]
        assert characters[0] == 0 < characters[1] < characters[2]
        assert rows[0].confidence > rows[1].confidence > rows[2].confidence


def test_goertzel_agrees_with_the_fourier_transform():
    time = np.arange(320) / RATE
    block = np.sin(2 * np.pi * 1000 * time) + 0.3 * np.sin(2 * np.pi * 600 * time)
    spectrum = np.abs(np.fft.rfft(block)) ** 2
    for frequency in (600, 1000, 1400):
        assert goertzel(block, frequency) == pytest.approx(spectrum[frequency // 25], abs=1e-6)


def test_error_rates_match_hand_counts():
    assert distance("kitten", "sitting") == 3
    assert distance("", "abc") == 3
    result = error_rates([("PUMP P-18 LEAKS", "PUMP P-13 LEAKS"), ("OK", "OK")])
    assert result.characters == pytest.approx(1 / 17)
    assert result.words == pytest.approx(1 / 4)
    assert result.numbers == 1  # One wrong character, and the only number is useless.


def test_word_errors_can_pass_one_hundred_percent():
    assert error_rates([("STOP", "S T OP")]).words == 3


@given(st.text(max_size=8), st.text(max_size=8), st.text(max_size=8))
def test_distance_is_a_metric(a, b, c):
    assert distance(a, b) == distance(b, a)
    assert (distance(a, b) == 0) == (a == b)
    assert distance(a, c) <= distance(a, b) + distance(b, c)


def test_storage_contract(blobs):
    key = blobs.put(b"hello")
    assert blobs.put(b"hello") == key
    assert blobs.keys() == {key}
    assert blobs.get(key) == b"hello"
    blobs.delete(key)
    blobs.delete(key)
    with pytest.raises(KeyError):
        blobs.get(key)


def test_folder_storage_rejects_paths_and_notices_damage(tmp_path):
    blobs = FolderBlobs(tmp_path / "blobs")
    with pytest.raises(KeyError):
        blobs.get("../secret")
    key = blobs.put(b"hello")
    (tmp_path / "blobs" / key).write_bytes(b"jello")
    with pytest.raises(ValueError, match="damaged"):
        blobs.get(key)


def test_all_three_kinds_become_searchable(pipeline):
    pipeline.save("a", "text", b"pump notes")
    pipeline.save("b", "image", draw("PUMP 7", 0.1, 1))
    pipeline.save("c", "audio", play("PUMP 8", 0.5, 1))
    assert pipeline.search("pump") == []
    pipeline.drain()
    assert [hit.document for hit in pipeline.search("pump")] == ["a", "b", "c"]


def test_deleted_document_vanishes_and_stays_gone(pipeline, blobs):
    pipeline.save("a", "text", b"secret plan")
    pipeline.save("b", "text", b"secret plan")
    pipeline.drain()
    pipeline.delete("a")
    assert [hit.document for hit in pipeline.search("secret")] == ["b"]
    assert pipeline.purge() == 0  # Document b has the same content and still needs it.
    pipeline.delete("b")
    assert pipeline.purge() == 1
    assert blobs.keys() == set()
    assert "secret plan" not in "\n".join(pipeline.db.iterdump())
    with pytest.raises(Conflict, match="was deleted"):
        pipeline.save("a", "text", b"back again")


def test_late_result_cannot_bring_a_deleted_document_back(pipeline):
    pipeline.save("a", "text", b"secret plan")
    job = pipeline.claim()
    reading = pipeline.extract(job)
    pipeline.delete("a")
    assert not pipeline.finish(job, reading)
    pipeline.drain()
    assert pipeline.search("secret") == []


def test_search_uses_the_newest_version_and_history_is_kept(pipeline):
    pipeline.save("a", "text", b"old words")
    pipeline.save("a", "text", b"new words", expected=1)
    newer = [pipeline.claim(), pipeline.claim()][::-1]
    for job in newer:  # The old version finishes last and must not win.
        assert pipeline.finish(job, pipeline.extract(job))
    assert pipeline.search("old") == []
    assert [hit.version for hit in pipeline.search("new")] == [2]
    assert pipeline.restore("a", 1, expected=2) == 3
    pipeline.drain()
    assert [hit.version for hit in pipeline.search("old")] == [3]


def test_saving_over_an_unseen_version_is_refused(pipeline):
    pipeline.save("a", "text", b"one")
    pipeline.save("a", "text", b"two", expected=1)
    with pytest.raises(Conflict, match="version 2, you started from 1"):
        pipeline.save("a", "text", b"also two", expected=1)


def test_silent_worker_loses_its_job_to_another(pipeline, clock):
    pipeline.save("a", "text", b"hello")
    first = pipeline.claim()
    assert pipeline.claim() is None
    clock.now = 61
    second = pipeline.claim()
    assert second.attempt == 2
    assert not pipeline.finish(first, pipeline.extract(first))
    assert pipeline.finish(second, pipeline.extract(second))
    rows = pipeline.db.execute("SELECT COUNT(*) FROM words").fetchone()
    assert rows == (1,)


def test_bad_file_fails_for_good_and_does_not_block_the_queue(pipeline):
    pipeline.save("bad", "image", b"not an image")
    pipeline.save("good", "text", b"hello")
    pipeline.drain()
    bad, good = pipeline.jobs()
    assert bad[2:4] == ("failed", MAX_ATTEMPTS)
    assert "not a PGM" in bad[4]
    assert good[2] == "done"


def test_job_survives_a_killed_worker(tmp_path):
    code = (
        "import os, sys; from pathlib import Path\n"
        "from w36_content_pipeline.pipeline import Pipeline\n"
        "from w36_content_pipeline.storage import FolderBlobs\n"
        "p = Pipeline(sys.argv[1] + '/db', FolderBlobs(Path(sys.argv[1]) / 'b'), lambda: 0.0)\n"
        "p.save('a', 'text', b'hello'); p.extract(p.claim()); os._exit(9)\n"
    )
    done = subprocess.run([sys.executable, "-c", code, str(tmp_path)], cwd=PROJECT, timeout=60)
    assert done.returncode == 9
    later = Pipeline(tmp_path / "db", FolderBlobs(tmp_path / "b"), lambda: 61.0)
    later.drain()
    assert [hit.text for hit in later.search("hello")] == ["hello"]
    later.db.close()


@pytest.mark.parametrize("command", [["sync", "--people", "1"], ["errors", "--noise=-1"]])
def test_command_line_rejects_impossible_values(command, capsys):
    assert main(command) == 2
    assert capsys.readouterr().err
