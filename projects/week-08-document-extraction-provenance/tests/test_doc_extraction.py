import hashlib
import zlib
from dataclasses import replace

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from w08_doc_extraction.__main__ import main
from w08_doc_extraction.experiment import (
    TRUTH,
    bad_files,
    character_error_rate,
    noise_sweep,
    try_file,
)
from w08_doc_extraction.fields import answer, correct, extract, load_rules, verify
from w08_doc_extraction.font import CHARACTERS, draw
from w08_doc_extraction.layout import Box, read_document
from w08_doc_extraction.ocr import read_picture
from w08_doc_extraction.pdf import MAX_STREAM, Lexer, PdfError, Ref
from w08_doc_extraction.sample import (
    Damage,
    build_pdf,
    image_object,
    sample_pdf,
    stream,
    ticket_picture,
    typed_page,
)

RULES = load_rules()
SAMPLE = sample_pdf()
CLEAN = sample_pdf(Damage(scratch=False))


def one_page(content: bytes, picture: bytes = b"null") -> bytes:
    page = b"<< /Type /Page /Contents 4 0 R /Resources"
    page += b" << /Font << /F1 5 0 R >> /XObject << /Im1 6 0 R >> >> >>"
    return build_pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] >>",
            page,
            # Really compressed, so a small file can hold a large page.
            stream(zlib.compress(content), " /Filter /FlateDecode", compress=False),
            b"<< /Type /Font /BaseFont /Courier >>",
            picture,
        ]
    )


def test_every_field_is_read_from_a_clean_document():
    fields = extract(CLEAN, RULES)
    assert [f.name for f in fields.values() if f.needs_review] == []
    assert fields["supplier"].value == "Hallam Parts"
    assert fields["report_net_weight"].value == "7240 kg"
    assert {n: fields[n].value for n in TRUTH} == TRUTH


def test_text_boxes_match_the_page_geometry():
    word = next(w for w in read_document(CLEAN) if w.text == "HP-20418")
    # Third line: 720 minus two leadings of 18. "Order: " is seven characters of 7.2 points.
    assert (word.page, word.method) == (1, "text")
    assert word.box.x0 == pytest.approx(72 + 7 * 7.2)
    assert word.box.x1 - word.box.x0 == pytest.approx(8 * 7.2)
    assert word.box.y0 == pytest.approx(720 - 36 - 0.2 * 12)


def test_scan_boxes_are_mapped_from_pixels_to_the_page():
    height = ticket_picture(Damage()).shape[0]
    word = next(w for w in read_document(CLEAN) if w.text == "W-5831")
    # Second line, ninth character: margin 12, pitch 18 and leading 33 pixels, 0.75 points each.
    assert word.box.x0 == pytest.approx(72 + (12 + 8 * 18) * 0.75)
    assert word.box.y1 == pytest.approx(400 + (height - 12 - 33) * 0.75)


def test_kerned_pieces_join_into_one_word():
    content = b"BT /F1 10 Tf 1 0 0 1 50 60 Tm [(Hel) -30 (lo \\(ok\\))] TJ ET"
    words = read_document(one_page(content))
    assert [w.text for w in words] == ["Hello", "(ok)"]
    assert words[0].box.x1 == pytest.approx(50 + 5 * 6 + 0.3)


def test_scratched_letter_is_misread_and_sent_to_a_person():
    seal = extract(SAMPLE, RULES)["seal_number"]
    assert seal.value == "808316"  # the B lost its left edge and now looks like an 8
    assert seal.needs_review
    assert any("confidence" in p for p in seal.problems)
    reply = answer("What is the seal number?", {**extract(SAMPLE, RULES)}, RULES)
    assert "808316" not in reply
    assert "Waiting for a person" in reply


def test_correction_keeps_the_machine_reading_and_the_location():
    seal = extract(SAMPLE, RULES)["seal_number"]
    fixed = correct(seal, "80B316", "reviewer-a")
    assert (fixed.value, fixed.machine_value, fixed.citation) == ("80B316", "808316", seal.citation)
    assert not fixed.needs_review


def test_answer_cites_a_box_that_can_be_checked():
    fields = extract(SAMPLE, RULES)
    net = fields["ticket_net_weight"]
    assert net.citation is not None
    reply = answer("What is the net weight on the ticket?", fields, RULES)
    assert reply.startswith("7240 KG (ocr, ")
    assert f"p3 [{net.citation.box}]" in reply
    assert verify(SAMPLE, net)
    moved = replace(net, citation=replace(net.citation, box=Box(0, 0, 50, 50)))
    assert not verify(SAMPLE, moved)
    assert not verify(CLEAN, net)  # a different file, even though the value is the same
    assert net.citation.document == hashlib.sha256(SAMPLE).hexdigest()


def test_unknown_question_is_not_answered():
    fields = extract(CLEAN, RULES)
    assert answer("Who drove the truck?", fields, RULES).startswith("The document has no field")


def test_sums_catch_a_confident_wrong_number():
    # A forged or misprinted ticket: every letter is clear, but the weights don't add up.
    lines = ["WEIGHBRIDGE TICKET", "TICKET: W-5831", "GROSS: 18640 KG", "TARE: 11400 KG"]
    picture = ticket_picture(Damage(), [*lines, "NET: 7420 KG", "SEAL: 80B316"])
    height, width = picture.shape
    good = sample_pdf()
    old = image_object(ticket_picture(Damage()))
    assert old in good
    assert picture.shape == (height, width)
    forged = _swap_object(good, old, image_object(picture))
    fields = extract(forged, RULES)
    assert fields["ticket_net_weight"].confidence == 1.0
    assert "gross minus tare is not net" in fields["ticket_net_weight"].problems
    assert fields["report_net_weight"].needs_review
    assert not fields["pallets"].needs_review


def _swap_object(data: bytes, old: bytes, new: bytes) -> bytes:
    """Replace the last object. Only the position of the table after it moves."""
    changed = data.replace(old, new)
    before, after = data.rfind(b"xref\n0"), changed.rfind(b"xref\n0")
    return changed.replace(b"startxref\n%d" % before, b"startxref\n%d" % after)


def test_every_bad_file_is_refused_with_its_own_reason():
    reasons = {name: try_file(data) for name, data in bad_files()}
    assert len(reasons) >= 12
    assert "accepted" not in reasons.values()
    assert len(set(reasons.values())) == len(reasons)


def test_expansion_limit_is_exact():
    at_limit = one_page(b" " * MAX_STREAM)
    assert try_file(at_limit) == "accepted"
    assert "expands past" in try_file(one_page(b" " * (MAX_STREAM + 1)))


def test_repeating_one_picture_is_limited():
    picture = image_object(np.full((30, 30), 255, np.uint8))
    assert try_file(one_page(b"/Im1 Do " * 5, picture)) == "accepted"
    assert "pictures on one page" in try_file(one_page(b"/Im1 Do " * 6, picture))


def test_rotated_text_is_refused_not_misplaced():
    with pytest.raises(PdfError, match="rotated"):
        read_document(one_page(b"BT /F1 10 Tf 0 1 -1 0 50 60 Tm (Up) Tj ET"))


@settings(max_examples=150, deadline=None)
@given(
    changes=st.lists(
        st.tuples(st.integers(0, 900), st.sampled_from(b"0129()<>[]/ RQ-.\\")), min_size=1
    )
)
def test_damaged_bytes_never_cause_an_unexpected_error(changes):
    data = bytearray(one_page(typed_page(["Hi there"], kerned=True) + b" /Im1 Do"))
    for position, byte in changes[:4]:
        data[position % (len(data) - 200)] = byte
    try_file(bytes(data))  # anything except PdfError would fail the test


@given(st.text(alphabet="ABCxyz()\\ 0123", max_size=40))
def test_strings_survive_escaping(text):
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    assert Lexer(f"({escaped})".encode()).value() == text


def test_references_are_told_apart_from_numbers():
    assert Lexer(b"[1 0 R 2 3]").value() == [Ref(1), 2, 3]


def test_every_character_is_recognised_on_a_clean_picture():
    text = CHARACTERS.replace(" ", "")
    words = read_picture(draw([text]))
    assert [w.text for w in words] == [text]
    assert words[0].confidence == 1.0


def test_blank_picture_gives_no_words():
    assert read_picture(np.full((200, 200), 255, np.uint8)) == []
    assert read_picture(np.zeros((3, 3), np.uint8)) == []


def test_noise_raises_errors_and_the_threshold_trades_work_for_safety():
    low, high = noise_sweep(RULES, [0.1, 0.3], threshold=0.0, scans=6)
    assert low.character_errors < high.character_errors
    strict = noise_sweep(RULES, [0.3], threshold=0.6, scans=6)[0]
    assert strict.accepted < high.accepted
    assert strict.accepted_wrong == 0


def test_character_error_rate_by_hand():
    assert character_error_rate("ABCD", "ABCD") == 0
    assert character_error_rate("ABCD", "AXC") == 0.5  # one swap and one missing letter


def test_command_line_round_trip_and_refusal(tmp_path, capsys):
    path = tmp_path / "pack.pdf"
    assert main(["make", "--out", str(path)]) == 0
    assert main(["read", str(path)]) == 0
    assert "Hallam Parts" in capsys.readouterr().out
    path.write_bytes(b"not a pdf")
    assert main(["read", str(path)]) == 1
    assert "not a PDF" in capsys.readouterr().err
