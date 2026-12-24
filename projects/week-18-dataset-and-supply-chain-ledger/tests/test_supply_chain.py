import datetime as dt
import json

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
from w18_supply_chain.__main__ import TODAY, forgeries, main
from w18_supply_chain.attest import NotTrusted, build_archive, explain_difference, naive_archive
from w18_supply_chain.bom import (
    Advisory,
    components,
    incomplete,
    load_advisories,
    load_lock,
    path_to,
    scan,
    to_cyclonedx,
    version_key,
)
from w18_supply_chain.data import CODE, STEPS, Row, load_rows, parse, synthetic_policy
from w18_supply_chain.ledger import LedgerError
from w18_supply_chain.release import (
    FIXTURES,
    build_release,
    fill_ledger,
    load_threats,
    rebuild,
    run_checks,
    threat_status,
)


@pytest.fixture
def ledger(tmp_path):
    return fill_ledger(tmp_path / "ledger")


def rows_of(ledger, ref):
    return load_rows(ledger.read(ledger.get(ref).output))


def parts_for(ledger, lock="lock-1"):
    return components(load_lock(FIXTURES / f"{lock}.json"), ledger, "router-model@2")


def test_two_dataset_versions_rebuild_byte_for_byte(ledger, tmp_path):
    other = fill_ledger(tmp_path / "another-machine")
    for ref in ("tickets@1", "tickets@2", "router-model@1", "router-model@2"):
        assert ledger.reproduce(ref, STEPS, CODE)
        assert other.get(ref) == ledger.get(ref)
    assert ledger.get("tickets@1").output != ledger.get("tickets@2").output


def test_reproduce_notices_a_changed_step_and_changed_code(ledger):
    steps = {**STEPS, "build-dataset": lambda inputs, params: b"something else"}
    assert not ledger.reproduce("tickets@2", steps, CODE)
    with pytest.raises(LedgerError, match="another version of the code"):
        ledger.reproduce("tickets@2", STEPS, "0" * 64)


def test_changed_blob_is_noticed_when_it_is_read(ledger):
    record = ledger.get("raw-january@1")
    (ledger.blobs / record.output).write_bytes(b"id,text,label\n")
    with pytest.raises(LedgerError, match="missing or was changed"):
        ledger.read(record.output)
    with pytest.raises(LedgerError, match="missing or was changed"):
        ledger.reproduce("tickets@1", STEPS, CODE)


def test_a_version_never_changes_its_meaning(ledger):
    with pytest.raises(LedgerError, match="already exists"):
        ledger.import_file("raw-january", "1", b"other content")
    same = (FIXTURES / "raw/january.csv").read_bytes()
    assert ledger.import_file("raw-january", "1", same) == ledger.get("raw-january@1")


def test_lineage_answers_both_directions(ledger):
    assert set(ledger.ancestors("router-model@2")) == {
        "tickets@2",
        "raw-january@1",
        "raw-february@1",
        "synthetic-a@1",
    }
    assert ledger.descendants("raw-february@1") == ["router-model@2", "tickets@2"]
    assert ledger.descendants("router-model@2") == []


def test_dataset_is_redacted_deduplicated_and_honours_deletion(ledger):
    rows = {r.id: r for r in rows_of(ledger, "tickets@2")}
    assert "[email]" in rows["ticket-004"].text
    assert "ticket-008" not in rows  # the same words as ticket-001
    assert "ticket-007" not in rows
    # An older version still holds the row. The lineage is how you find it.
    old = {r.id: r for r in rows_of(ledger, "tickets@1")}
    assert "[phone]" in old["ticket-007"].text


def test_rows_keep_their_split_between_versions(ledger):
    old = {r.id: r.split for r in rows_of(ledger, "tickets@1")}
    new = {r.id: r.split for r in rows_of(ledger, "tickets@2")}
    assert all(new[i] == split for i, split in old.items() if i in new)
    assert "test" in old.values()


@pytest.mark.parametrize(
    "change",
    [
        {"label": "other"},
        {"id": "7"},
        {"text": "short"},
        {"origin": "synthetic"},
        {"generator": "a model"},
        {"extra": 1},
    ],
)
def test_row_type_rejects_bad_rows(change):
    good = {"id": "ticket-001", "text": "long enough", "label": "billing", "origin": "recorded"}
    Row.model_validate(good)
    with pytest.raises(ValidationError):
        Row.model_validate({**good, **change})


def test_synthetic_policy_finds_every_seeded_problem(ledger):
    rows = rows_of(ledger, "tickets@2")
    assert synthetic_policy(rows) == []
    batch = parse("synthetic-b", (FIXTURES / "synthetic/b.jsonl").read_bytes())
    recorded = [r for r in rows if r.origin == "recorded"]
    problems = " | ".join(synthetic_policy([*recorded, *batch]))
    for expected in ("limit 30%", "almost a copy of ticket-001", "contact details"):
        assert expected in problems
    in_test = batch[3].model_copy(update={"split": "test"})
    assert "test split" in synthetic_policy([*recorded, in_test])[0]


def test_bom_connects_code_model_and_data(ledger):
    parts = parts_for(ledger)
    assert path_to(parts, "raw-february@1") == [
        "ticket-router@1.0.0",
        "router-model@2",
        "tickets@2",
        "raw-february@1",
    ]
    assert path_to(parts, "nothing@1") == []
    bom = to_cyclonedx(parts)
    listed = bom["components"]
    assert isinstance(listed, list)
    assert {c["type"] for c in listed} == {"machine-learning-model", "data", "library"}


def test_incomplete_bom_is_reported(ledger):
    parts = parts_for(ledger)
    assert incomplete(parts) == ["tablefmt@1.4.0 has no licence"]
    assert "raw-january@1, which isn't listed" in " ".join(
        incomplete([p for p in parts if p.ref != "raw-january@1"])
    )


def test_scan_finds_indirect_libraries_and_respects_fixed_versions(ledger):
    advisories, waivers = load_advisories(FIXTURES / "advisories.json")
    findings, waived = scan(parts_for(ledger), advisories, waivers, TODAY)
    assert len(findings) == 1 and "webkit-mini > yamlette" in findings[0]
    assert len(waived) == 1
    assert scan(parts_for(ledger, "lock-2"), advisories, waivers, TODAY)[0] == []


def test_waiver_ends_on_its_date(ledger):
    advisories, waivers = load_advisories(FIXTURES / "advisories.json")
    parts = parts_for(ledger, "lock-2")
    assert scan(parts, advisories, waivers, dt.date(2026, 6, 30))[0] == []
    assert "EX-2026-021" in scan(parts, advisories, waivers, dt.date(2026, 7, 1))[0][0]


@given(st.lists(st.integers(0, 30), min_size=1, max_size=4))
def test_versions_compare_as_numbers(numbers):
    text = ".".join(map(str, numbers))
    assert version_key(text) == version_key(text + ".0")
    assert version_key(text) < version_key(text + ".1")
    assert version_key("2.9.1") < version_key("2.10.0")


def test_unreadable_version_stops_the_scan(ledger):
    odd = Advisory(id="X", library="yamlette", introduced="1", fixed="2.0rc1", summary="")
    with pytest.raises(ValueError, match="can't compare"):
        scan(parts_for(ledger), [odd], [], TODAY)


def test_forged_releases_are_refused(ledger):
    attempts = forgeries(ledger, build_release(ledger, "lock-2"))
    assert len(attempts) == 5
    for attempt in attempts.values():
        with pytest.raises(NotTrusted):
            attempt()


def test_reproducible_archive_ignores_file_times(ledger):
    release = build_release(ledger, "lock-2")
    early, late = (rebuild(ledger, release, build_archive, t) for t in (10**9, 2 * 10**9))
    assert early == late == release.archive
    a, b = (rebuild(ledger, release, naive_archive, t) for t in (10**9, 2 * 10**9))
    assert a != b and explain_difference(a, b) == ["mtime"]


def test_every_measured_threat_points_to_a_real_check(ledger):
    bad = run_checks(ledger, build_release(ledger, "lock-1"), TODAY)
    status = {t.id: threat_status(t, bad) for t in load_threats()}
    assert status["T3"] == status["T4"] == "OPEN"
    assert status["T7"] == "accepted"
    broken = load_threats()[0].model_copy(update={"measure": "no-such-check"})
    with pytest.raises(ValueError, match="unknown check"):
        threat_status(broken, bad)


def test_command_line_blocks_and_releases(capsys):
    assert main(["release", "--lock", "lock-1"]) == 1
    assert main(["release"]) == 0
    assert main(["release", "--today", "2026-07-01"]) == 1
    assert main(["trace", "nothing@1"]) == 2
    capsys.readouterr()
    assert main(["bom"]) == 0
    assert json.loads(capsys.readouterr().out)["specVersion"] == "1.6"
