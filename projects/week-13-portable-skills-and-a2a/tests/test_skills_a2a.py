import asyncio
import json

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st
from w13_skills_a2a.__main__ import COMMITS, CSV, main
from w13_skills_a2a.a2a import CARD, create_app
from w13_skills_a2a.client import Client, RemoteError
from w13_skills_a2a.selection import VAGUE, Request, evaluate, load_requests, select
from w13_skills_a2a.skills import (
    Session,
    SkillError,
    discover,
    everything_up_front,
    read_label,
    run_script,
    safe_path,
)
from w13_skills_a2a.taxonomy import Step, Trajectory, classify, disagreements, load_runs

SKILLS = discover()
CSV_SKILL = SKILLS["csv-health-check"]
LABELS = {s.name: s.description for s in SKILLS.values()}


def make_skill(folder, text, name="demo-skill"):
    root = folder / name
    (root / "scripts").mkdir(parents=True)
    (root / "SKILL.md").write_text(text)
    return root


def exchange(work, skill=CSV_SKILL):
    async def go():
        transport = httpx.ASGITransport(app=create_app(skill))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
            return await work(http)

    return asyncio.run(go())


def rpc(method, params, version="1.0", path="/a2a"):
    async def work(http):
        body = {"jsonrpc": "2.0", "id": 7, "method": method, "params": params}
        return (await http.post(path, json=body, headers={"A2A-Version": version})).json()

    return exchange(work)


# Loading


def test_each_layer_costs_tokens_only_when_opened():
    session = Session(SKILLS)
    labels_only = session.total
    body = session.open("csv-health-check")
    assert "check_csv.py" in body and "description:" not in body
    after_body = session.total
    session.run("csv-health-check", "scripts/check_csv.py", ["--key", "sku"], CSV)
    source = safe_path(CSV_SKILL, "scripts/check_csv.py").read_text()
    assert labels_only < after_body < session.total < everything_up_front(SKILLS)
    assert session.loaded[-1][1] < len(source) / 4


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("no frontmatter", "must start with frontmatter"),
        ("---\nname: other-name\ndescription: x\n---\nbody", "match the folder"),
        ("---\nname: demo-skill\n---\nbody", "1 to 1024"),
        ("---\nname: demo-skill\ndescription: " + "x" * 1025 + "\n---\n", "1 to 1024"),
        ("---\nname: demo-skill\nmetadata:\n  a: b\n---\n", "unsupported frontmatter"),
    ],
)
def test_invalid_skills_are_rejected(tmp_path, text, message):
    with pytest.raises(SkillError, match=message):
        read_label(make_skill(tmp_path, text))


@pytest.mark.parametrize(
    "path",
    ["../changelog-notes/SKILL.md", "/etc/hosts", "scripts/../../../project.json", ".", "a\0b"],
)
def test_paths_outside_the_skill_are_refused(path):
    with pytest.raises(SkillError):
        safe_path(CSV_SKILL, path)


@given(st.lists(st.sampled_from(["..", ".", "scripts", "references", "fixes.md", "/", "~"])))
def test_any_path_that_resolves_is_inside_the_skill(parts):
    try:
        path = safe_path(CSV_SKILL, "/".join(parts))
    except SkillError:
        return
    assert path.is_relative_to(CSV_SKILL.root) and path.is_file()


def test_a_symlink_cannot_lead_out_of_the_skill(tmp_path):
    root = make_skill(tmp_path, "---\nname: demo-skill\ndescription: d\n---\n")
    (tmp_path / "outside.txt").write_text("private")
    (root / "notes.txt").symlink_to(tmp_path / "outside.txt")
    with pytest.raises(SkillError, match="has no file"):
        safe_path(read_label(root), "notes.txt")


def test_only_scripts_run_and_they_get_no_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO_SETTING", "visible")
    root = make_skill(tmp_path, "---\nname: demo-skill\ndescription: d\n---\n")
    (root / "scripts/env.py").write_text("import os\nprint(os.environ.get('DEMO_SETTING'))")
    (root / "loose.py").write_text("print('ran')")
    skill = read_label(root)
    assert run_script(skill, "scripts/env.py", [], "").strip() == "None"
    with pytest.raises(SkillError, match="directly in scripts"):
        run_script(skill, "loose.py", [], "")


# The two skills


def test_changelog_smoke_keeps_every_commit():
    text = run_script(
        SKILLS["changelog-notes"], "scripts/group_commits.py", ["--version", "1.5.0"], COMMITS
    )
    assert all(line.split()[0] in text for line in COMMITS.splitlines())
    assert text.index("Breaking changes") < text.index("Added") < text.index("Needs a person")


def test_csv_smoke_finds_each_planted_problem():
    report = json.loads(run_script(CSV_SKILL, "scripts/check_csv.py", ["--key", "sku"], CSV))
    assert report == {
        "rows_checked": 6,
        "key": "sku",
        "uneven_rows": [6],
        "duplicate_keys": {"K-101": [3, 4]},
        "missing_values": {"price": [7]},
        "mixed_types": {"quantity": [5]},
    }


@pytest.mark.parametrize(
    ("name", "script", "args"),
    [
        ("changelog-notes", "scripts/group_commits.py", ["--version", "1"]),
        ("csv-health-check", "scripts/check_csv.py", ["--key", "sku"]),
    ],
)
def test_scripts_fail_loudly_on_empty_input(name, script, args):
    with pytest.raises(SkillError, match="failed: no"):
        run_script(SKILLS[name], script, args, "")


# Choosing


def test_selection_evaluation_reports_wrong_picks_of_both_kinds():
    _, wrong = evaluate(load_requests(), LABELS)
    missed = [r.text for r, pick in wrong if pick is None]
    needless = [r.text for r, pick in wrong if r.expected is None]
    assert "What shipped since Tuesday?" in missed
    assert "Which git commit introduced this bug?" in needless


def test_precision_and_recall_are_counted_per_skill():
    requests = [
        Request("release notes changelog", "changelog-notes"),
        Request("hello", "changelog-notes"),
        Request("git commits please", None),
    ]
    scores = {s.skill: s for s in evaluate(requests, LABELS)[0]}
    assert scores["changelog-notes"][1:] == (0.5, 0.5)
    assert scores["csv-health-check"].precision is None


def test_vague_descriptions_choose_worse():
    good, vague = (len(evaluate(load_requests(), labels)[1]) for labels in (LABELS, VAGUE))
    assert good < vague
    assert select("anything", {}) is None


# Protocols


def test_agent_asks_then_finishes_the_same_task():
    async def work(http):
        client = Client(http)
        url = await client.card_url()
        task = await client.send(url, "m-1", [CSV])
        assert task["status"]["state"] == "TASK_STATE_INPUT_REQUIRED"
        await client.send(url, "m-2", ["sku"], task["id"])
        return task["id"], await client.wait(url, task["id"])

    task_id, done = exchange(work)
    assert done["id"] == task_id
    assert done["artifacts"][0]["parts"][0]["data"]["uneven_rows"] == [6]


def test_a_repeated_message_does_not_start_a_second_task():
    async def work(http):
        client = Client(http)
        first = await client.send("/a2a", "m-1", [CSV])
        again = await client.send("/a2a", "m-1", [CSV])
        other = await client.send("/a2a", "m-2", [CSV])
        return first["id"], again["id"], other["id"]

    first, again, other = exchange(work)
    assert first == again != other


def test_a_finished_task_takes_no_messages_and_cannot_be_canceled():
    async def work(http):
        client = Client(http)
        task = await client.send("/a2a", "m-1", [CSV, "sku"])
        await client.wait("/a2a", task["id"])
        with pytest.raises(RemoteError, match="-32004"):
            await client.send("/a2a", "m-2", ["name"], task["id"])
        with pytest.raises(RemoteError, match="-32002"):
            await client._post("/a2a", "CancelTask", {"id": task["id"]})

    exchange(work)


def test_cancel_wins_over_work_in_progress():
    async def work(http):
        client = Client(http)
        task = await client.send("/a2a", "m-1", [CSV, "sku"])
        await client._post("/a2a", "CancelTask", {"id": task["id"]})
        return await client.wait("/a2a", task["id"])

    done = exchange(work)
    assert done["status"]["state"] == "TASK_STATE_CANCELED" and "artifacts" not in done


def test_a_bad_answer_fails_the_task_with_a_reason():
    async def work(http):
        client = Client(http)
        task = await client.send("/a2a", "m-1", [CSV, "colour"])
        return await client.wait("/a2a", task["id"])

    status = exchange(work)["status"]
    assert status["state"] == "TASK_STATE_FAILED"
    assert "colour" in status["message"]["parts"][0]["text"]


def test_protocol_errors_have_their_own_codes():
    assert rpc("GetTask", {"id": "task-9"})["error"]["code"] == -32001
    assert rpc("GetTask", {"id": "task-9"}, version="0.3")["error"]["code"] == -32009
    assert rpc("message/send", {})["error"]["code"] == -32601
    assert rpc("SendMessage", {})["error"]["code"] == -32602
    assert {"name", "supportedInterfaces", "capabilities", "skills"} <= CARD.keys()


def test_the_tool_needs_every_input_at_once():
    bad = rpc("tools/call", {"name": "check_csv", "arguments": {"csv": CSV}}, path="/mcp")
    assert bad["result"]["isError"] and "key" in bad["result"]["content"][0]["text"]
    arguments = {"csv": CSV, "key": "sku"}
    good = rpc("tools/call", {"name": "check_csv", "arguments": arguments}, path="/mcp")
    assert good["result"]["structuredContent"]["rows_checked"] == 6


# Failures


def test_the_earliest_failure_is_the_one_named():
    run = Trajectory(
        id="x",
        wanted="csv-health-check",
        correct=False,
        label="wrong skill",
        steps=[
            Step(kind="select", name="changelog-notes"),
            Step(kind="script", name="group_commits.py", ok=False),
            Step(kind="answer", claims_success=True),
        ],
    )
    assert classify(run) == "wrong skill"
    assert classify(run.model_copy(update={"wanted": "changelog-notes"})) == "error hidden"


def test_rules_and_people_disagree_on_one_recorded_run():
    assert [(run.id, found) for run, found in disagreements(load_runs())] == [
        ("J10", "wrong content")
    ]


def test_command_line_reports_a_failed_script(capsys):
    assert main(["run", "csv-health-check", "colour"]) == 2
    assert "no column named" in capsys.readouterr().err
