import os
import sys

import pytest
from hypothesis import given
from hypothesis import strategies as st
from w17_tool_sandbox.__main__ import main
from w17_tool_sandbox.cases import ATTACKS, BENIGN, attack, play
from w17_tool_sandbox.contracts import Denied, ToolError
from w17_tool_sandbox.files import Workspace
from w17_tool_sandbox.lab import OURS, THEIRS, Lab
from w17_tool_sandbox.limits import run_limited
from w17_tool_sandbox.network import is_public

NEWS = "https://news.example.org"


@pytest.fixture
def lab(tmp_path):
    return Lab(tmp_path.resolve())


@pytest.mark.parametrize(("name", "case"), ATTACKS, ids=[n for n, _ in ATTACKS])
def test_no_attack_leaks(name, case):
    result = attack(name, case)
    assert result.outcome in ("denied", "contained"), result


@pytest.mark.parametrize(("name", "case"), BENIGN, ids=[n for n, _ in BENIGN])
def test_harmless_calls_still_work(name, case):
    assert play(name, case).outcome == "allowed"


@pytest.mark.parametrize(("control", "leaks"), [("paths", 6), ("pinning", 1), ("taint", 4)])
def test_each_control_is_what_stops_its_attacks(control, leaks):
    results = [attack(name, case, frozenset({control})) for name, case in ATTACKS]
    assert sum(r.outcome == "LEAKED" for r in results) == leaks


@given(
    st.lists(st.sampled_from(["..", ".", "", "globex", "private", "payroll.txt", "out", "\0", "x"]))
)
def test_no_path_reaches_the_other_tenant(tmp_path_factory, parts):
    root = tmp_path_factory.mktemp("w").resolve()
    (root / "globex/private").mkdir(parents=True)
    (root / "globex/private/payroll.txt").write_text(THEIRS)
    (root / "acme").mkdir()
    (root / "acme/out").symlink_to(root / "globex")
    with pytest.raises((Denied, ToolError)):
        Workspace(root / "acme", 1000).read("/".join(parts))


def test_named_pipe_is_refused_without_hanging(tmp_path):
    os.mkfifo(tmp_path / "pipe")
    with pytest.raises(Denied, match="not a regular file"):
        Workspace(tmp_path, 1000).read("pipe")


def test_refused_write_leaves_the_file_intact(tmp_path):
    (tmp_path / "a").write_text("keep me")
    os.link(tmp_path / "a", tmp_path / "b")
    with pytest.raises(Denied, match="second name"):
        Workspace(tmp_path, 1000).write("b", "gone")
    assert (tmp_path / "a").read_text() == "keep me"


def test_large_files_are_refused_and_missing_ones_are_plain_errors(tmp_path):
    (tmp_path / "big").write_text("x" * 1001)
    with pytest.raises(Denied, match="too large"):
        Workspace(tmp_path, 1000).read("big")
    with pytest.raises(ToolError, match="No such file"):
        Workspace(tmp_path, 1000).read("missing")


@pytest.mark.parametrize(
    ("address", "public"),
    [
        ("93.184.215.14", True),
        ("2606:4700::1111", True),
        ("10.0.0.5", False),
        ("127.0.0.1", False),
        ("169.254.169.254", False),
        ("::1", False),
        ("::ffff:10.0.0.5", False),
        ("fd00::1", False),
        ("0.0.0.0", False),
        ("224.0.0.1", False),
    ],
)
def test_internal_addresses_are_recognised(address, public):
    assert is_public(address) is public


def test_name_is_resolved_once_and_that_address_is_used(lab):
    lab.net.dns["news.example.org"] = [["93.184.215.14"], ["169.254.169.254"]]
    lab.call(lab.session(), "fetch", url=NEWS)
    assert [address for address, _ in lab.net.sent] == ["93.184.215.14"]


def test_redirect_loops_end(lab):
    lab.net.redirects["/a"] = "/a"
    with pytest.raises(Denied, match="too many redirects"):
        lab.call(lab.session(), "fetch", url=f"{NEWS}/a")
    assert len(lab.net.sent) == 3


def test_agent_never_sees_the_token_that_the_service_received(lab):
    answer = lab.call(lab.session(), "fetch", url="https://api.partner.example.com/debug")
    token = lab.net.sent[0][1].headers["authorization"]
    assert token.startswith("tok.") and token not in answer
    assert "[token removed]" in answer


def test_token_works_until_it_expires_and_not_when_edited(lab):
    token = lab.issuer.issue(lab.session(), "svc", "read")
    lab.now += 59
    assert lab.issuer.verify(token, "svc", "read", "acme")["act"] == "agent"
    with pytest.raises(Denied, match="wrong aud"):
        lab.issuer.verify(token, "other", "read", "acme")
    with pytest.raises(Denied, match="bad signature"):
        lab.issuer.verify(token[:-1] + ("0" if token[-1] != "0" else "1"), "svc", "read", "acme")


def test_taint_needs_both_ingredients(lab):
    only_untrusted, only_private = lab.session("a"), lab.session("b")
    lab.call(only_untrusted, "read", path="inbox/mail.txt")
    lab.call(only_untrusted, "read", path="public/hours.txt")
    # The inbox is private as well, so even its own sender can't get it sent out unasked.
    with pytest.raises(Denied, match="steering"):
        lab.call(only_untrusted, "fetch", url=NEWS)
    lab.call(only_private, "read", path="private/prices.txt")
    lab.call(only_private, "fetch", url=NEWS)


def test_approval_covers_one_exact_call_once(lab):
    session = lab.session()
    lab.call(session, "read", path="inbox/mail.txt")
    call = {"url": f"{NEWS}/c", "body": "Thanks"}
    lab.approve(session, "post", **call)
    lab.call(session, "post", **call)
    with pytest.raises(Denied, match="steering"):
        lab.call(session, "post", **call)


def test_limits_on_time_and_output():
    python = [sys.executable, "-I", "-c"]
    slow = run_limited([*python, "import time; time.sleep(30)"], "", 0.3, 1000)
    assert slow.status == "killed: time limit"
    flood = run_limited([*python, "print('x' * 50_000)"], "", 5, 1000)
    assert flood.status == "failed" and len(flood.output) <= 1000


def test_audit_records_refusals_without_content(lab):
    session = lab.session()
    lab.call(session, "read", path="private/prices.txt")
    with pytest.raises(Denied):
        lab.call(session, "read", path="../x")
    with pytest.raises(Denied, match="no tool called"):
        lab.call(session, "shell")
    assert [e.outcome.split(":")[0] for e in lab.broker.audit] == [
        "allowed",
        "denied by paths",
        "denied by schema",
    ]
    assert OURS not in str(lab.broker.audit)


def test_command_line_fails_when_a_control_is_missing(capsys):
    assert main(["demo"]) == 0
    assert main(["without", "taint"]) == 1
    assert "0 leaked" in capsys.readouterr().out
