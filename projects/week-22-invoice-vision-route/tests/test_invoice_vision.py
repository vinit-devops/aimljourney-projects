import json

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from w22_invoice_vision.__main__ import main
from w22_invoice_vision.checks import problems
from w22_invoice_vision.contracts import FIELDS, Case, Reading, cents, money
from w22_invoice_vision.evaluate import Bench, grade, noise_sweep
from w22_invoice_vision.layout import phrases, regions
from w22_invoice_vision.plugin import InvoicePlugin, PluginError, Registry
from w22_invoice_vision.render import Document, build, draw, lay_out, make_invoice, rotate
from w22_invoice_vision.router import choose, extract, read_image
from w22_invoice_vision.text_layer import read_text
from w22_invoice_vision.vision import find_skew, image_tokens, read_grid

BENCH = Bench()


def invoice_case(condition: str, layout: str = "rows", seed: int = 50, **extra: object) -> Case:
    return Case.model_validate(
        {"id": "t", "layout": layout, "condition": condition, "seed": seed, **extra}
    )


def routed(case: Case, **options):
    document, issued = build(case)
    result = extract(document, **options)
    return result, grade(result.reading, issued)


@pytest.mark.parametrize("layout", ["rows", "columns"])
@pytest.mark.parametrize("seed", range(60, 64))
def test_pixels_alone_give_back_every_field(layout, seed):
    result, marks = routed(invoice_case("scan", layout, seed))
    assert all(marks.values()), marks
    assert result.route == "vision" and not result.needs_review


def test_text_in_column_order_loses_its_values_and_goes_to_vision():
    document, _ = build(invoice_case("clean", "columns"))
    assert "total" not in read_text(document.text_layer or "").fields
    route, reason = choose(document)
    assert route == "vision" and "layout" in reason


def test_table_columns_are_found_by_heading_not_by_position():
    # The columns layout prints AMOUNT before UNIT; swapping them would break the arithmetic.
    invoice = make_invoice(50, large=False)
    reading = read_image(Document("t", draw(lay_out(invoice, "columns")), None))
    assert tuple(reading.lines) == invoice.lines


def test_regions_are_named_in_reading_order():
    document, _ = build(invoice_case("scan", "columns"))
    kinds = [r.kind for r in regions(phrases(read_grid(document.pixels)))]
    assert kinds == ["title", "header", "table", "totals"]


@pytest.mark.parametrize("degrees", [-4.0, -1.5, 0.0, 2.5, 4.0])
def test_skew_is_measured_and_undone(degrees):
    page = rotate(draw(lay_out(make_invoice(50, False), "rows")), degrees)
    assert find_skew(page) == pytest.approx(degrees, abs=0.15)
    assert not problems(read_image(Document("t", page, None)))


def test_rotation_beyond_the_search_range_is_reviewed_not_guessed():
    result, _ = routed(invoice_case("rotated", level=9.0))
    assert result.needs_review


def test_blank_page_is_reviewed():
    result = extract(Document("blank", np.zeros((400, 600)), None))
    assert result.needs_review and set(result.reading.fields) == set()


@pytest.mark.parametrize("layout", ["rows", "columns"])
def test_tampered_total_fails_the_arithmetic_check(layout):
    result, _ = routed(invoice_case("tampered_total", layout))
    assert result.needs_review
    assert "subtotal plus tax is not the total" in result.problems


def test_consistent_tampering_passes_every_check():
    """A known limit. Only outside evidence, such as a purchase order, would catch it."""
    result, marks = routed(invoice_case("tampered_everything", large=True))
    assert not result.needs_review and not marks["total"]


def test_hidden_text_is_caught_only_when_pixels_are_compared():
    case = invoice_case("hidden_text", large=True)
    compared, _ = routed(case)
    trusted, marks = routed(case, verify_above=10**9)
    assert compared.route == "both" and any("image says" in p for p in compared.problems)
    assert trusted.route == "text" and not trusted.needs_review and not marks["total"]


def test_wrong_character_map_is_escalated_and_corrected():
    # Seed 18 contains the digits that this broken map swaps.
    result, marks = routed(invoice_case("swapped_digits", seed=18))
    assert result.route_reason == "text layer fails its own arithmetic"
    assert all(marks.values())


def test_routing_never_costs_more_than_reading_both_and_text_is_cheapest():
    routed_score, both, text = (BENCH.score(p) for p in ("routed", "both", "text"))
    for a, b in zip(routed_score.outcomes, both.outcomes, strict=True):
        assert a.extraction.input_tokens <= b.extraction.input_tokens
    assert text.model_cost < routed_score.model_cost < both.model_cost


def test_every_accepted_mistake_is_one_we_can_name():
    wrong = BENCH.score("routed").wrong_accepted
    assert wrong == ["hidden-text-small", "tampered-all"]
    assert BENCH.score("vision").wrong_accepted == ["tampered-all"]


def test_noise_lowers_accuracy_but_does_not_slip_past_review():
    rows = noise_sweep([0.0, 0.25, 0.4], repeats=3)
    accuracies = [r[1] for r in rows]
    assert accuracies[0] == 1.0 and accuracies == sorted(accuracies, reverse=True)
    assert accuracies[-1] < 0.2 and all(r[3] == 0 for r in rows)


def test_missing_fields_are_reported_one_by_one():
    found = problems(Reading(fields={}, lines=[]))
    assert all(f"{name} missing" in found for name in FIELDS)


def test_image_tokens_count_whole_patches():
    assert image_tokens(np.zeros((28, 28))) == 1
    assert image_tokens(np.zeros((29, 56))) == 4


@given(st.integers(0, 10**9))
def test_money_round_trips(value):
    assert cents(money(value)) == value


@pytest.mark.parametrize("text", ["12O.00", "12.0", "-1.00", "1,200.00", "", ".50", "12"])
def test_amounts_with_reading_mistakes_are_not_repaired(text):
    assert cents(text) is None


@settings(max_examples=15, deadline=None)
@given(st.integers(0, 10_000), st.sampled_from(["rows", "columns"]), st.booleans())
def test_any_clean_invoice_survives_drawing_and_reading(seed, layout, large):
    invoice = make_invoice(seed, large)
    reading = read_image(Document("t", draw(lay_out(invoice, layout)), None))
    assert all(grade(reading, invoice).values())


def test_plugin_validates_input_and_hides_nothing_about_review():
    registry = Registry([InvoicePlugin(BENCH.documents)])
    answer = registry.call("invoice.extract", {"document_id": "tampered-total-1"})
    assert answer["needs_review"] is True and answer["schema_version"] == 1
    for arguments, code in [
        ({"document_id": "../etc/passwd"}, "bad_input"),
        ({"document_id": "clean-1", "skip_review": True}, "bad_input"),
        ({"document_id": "nope"}, "unknown_document"),
    ]:
        with pytest.raises(PluginError) as caught:
            registry.call("invoice.extract", arguments)
        assert caught.value.code == code
    with pytest.raises(ValueError, match="share a name"):
        Registry([InvoicePlugin({}), InvoicePlugin({})])


def test_cli_reports_unknown_documents_and_bad_json(capsys):
    assert main(["inspect", "missing"]) == 2
    assert main(["call", "{"]) == 2
    assert main(["call", json.dumps({"document_id": "clean-1"})]) == 0
    assert '"route": "text"' in capsys.readouterr().out
