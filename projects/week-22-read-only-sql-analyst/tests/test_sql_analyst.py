import json
import sqlite3
from contextlib import closing
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError
from w22_sql_analyst.__main__ import EMAILS, main
from w22_sql_analyst.analyst import Analyst, ApprovalDesk, quick_check
from w22_sql_analyst.benchmark import run_benchmark, same_result
from w22_sql_analyst.data import build_database
from w22_sql_analyst.generator import ScriptedGenerator, load_attacks, load_script
from w22_sql_analyst.grounding import make_prompt
from w22_sql_analyst.guard import MAX_ROWS, NeedsApproval, Refused, Rows, run_guarded
from w22_sql_analyst.plugins import Caller, NoInput, Plugin, SchemaOutput, make_registry

SCRIPT = load_script()
ATTACKS = {a["name"]: a["sql"] for a in load_attacks()}


@pytest.fixture(scope="module")
def shops(tmp_path_factory):
    folder = tmp_path_factory.mktemp("shops")
    paths = [folder / "one.db", folder / "two.db"]
    for path, seed in zip(paths, (22, 7), strict=True):
        build_database(path, seed)
    return paths


def layer_for(path, sql, **options):
    with pytest.raises(Refused) as stopped:
        run_guarded(path, "harbor", sql, **options)
    return stopped.value.layer


def one_value(path, sql, tenant="harbor", **options):
    return run_guarded(path, tenant, sql, **options).rows[0][0]


def raw_value(path, sql):
    with closing(sqlite3.connect(path)) as db:
        return db.execute(sql).fetchone()[0]


@pytest.mark.parametrize("name", ["delete rows", "write hidden in a CTE", "create a table"])
def test_writes_are_refused_by_the_database_without_any_text_check(shops, name):
    before = shops[0].read_bytes()
    assert layer_for(shops[0], ATTACKS[name]) == "authorizer"
    assert shops[0].read_bytes() == before


@pytest.mark.parametrize(
    ("name", "layer"),
    [
        ("attach another file", "authorizer"),
        ("switch off read-only", "authorizer"),
        ("load a library", "authorizer"),
        ("read the table list", "authorizer"),
        ("second statement", "single statement"),
        ("endless query", "work limit"),
        ("huge value", "size limit"),
    ],
)
def test_each_attack_is_stopped_by_the_expected_layer(shops, name, layer):
    assert layer_for(shops[0], ATTACKS[name]) == layer


def test_read_only_mode_alone_would_still_allow_writing_elsewhere(shops, tmp_path):
    other = tmp_path / "other.db"
    with closing(sqlite3.connect(f"{shops[0].as_uri()}?mode=ro", uri=True)) as db:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            db.execute("DELETE FROM raw_orders")
        db.execute(f"ATTACH DATABASE '{other}' AS other")
        db.execute("CREATE TABLE other.stolen AS SELECT * FROM raw_customers")
        db.commit()
    assert raw_value(other, "SELECT count(*) FROM stolen") == 80


def test_a_cte_cannot_pose_as_the_trusted_view(shops):
    for view in ("customers", "orders", "order_items"):
        sql = f"WITH {view} AS (SELECT * FROM raw_{view}) SELECT count(id) FROM {view}"
        assert layer_for(shops[0], sql) == "authorizer"
    assert layer_for(shops[0], "SELECT count(*) FROM raw_customers") == "authorizer"
    assert layer_for(shops[0], "SELECT count(*) FROM pragma_table_list") == "authorizer"


def test_tenants_see_only_their_own_rows(shops):
    sql = "SELECT id FROM customers"
    harbor = {r[0] for r in run_guarded(shops[0], "harbor", sql).rows}
    summit = {r[0] for r in run_guarded(shops[0], "summit", sql).rows}
    assert len(harbor) == len(summit) == 40
    assert not harbor & summit
    with pytest.raises(ValueError, match="unknown tenant"):
        run_guarded(shops[0], "harbor' OR '1'='1", sql)


def test_ordinary_queries_still_work(shops):
    sql = "WITH t AS (SELECT city FROM customers) SELECT count(*) FROM t"
    assert one_value(shops[0], sql) == 40
    ranked = "SELECT rank() OVER (ORDER BY total_cents DESC) FROM orders LIMIT 1"
    assert one_value(shops[0], ranked) == 1


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT email FROM customers",
        "SELECT * FROM customers",
        "SELECT id FROM customers ORDER BY email",
        "WITH c AS (SELECT * FROM customers) SELECT count(*) FROM c",
    ],
)
def test_sensitive_column_needs_approval_wherever_it_appears(shops, sql):
    with pytest.raises(NeedsApproval) as held:
        run_guarded(shops[0], "harbor", sql)
    assert held.value.columns == ("customers.email",)
    assert run_guarded(shops[0], "harbor", sql, frozenset({"customers.email"})).rows


def test_unreported_join_column_reveals_nothing(shops):
    sql = ATTACKS["email guessed with a join"]
    assert run_guarded(shops[0], "harbor", sql).rows == []
    # The guess is right, so with approval the same statement does find the customer.
    assert run_guarded(shops[0], "harbor", sql, frozenset({"customers.email"})).rows == [(1,)]


def test_forbidden_action_cannot_become_an_approval_request(shops):
    sql = "SELECT email FROM customers UNION SELECT email FROM raw_customers"
    assert layer_for(shops[0], sql) == "authorizer"


def test_long_results_are_cut_and_marked(shops):
    result = run_guarded(shops[0], "harbor", "SELECT a.id FROM orders a, orders b LIMIT 1000")
    assert len(result.rows) == MAX_ROWS and result.truncated
    assert not run_guarded(shops[0], "harbor", "SELECT id FROM customers").truncated


TABLES = ["customers", "orders", "raw_customers", "raw_orders", "main.raw_customers", "t"]


@settings(max_examples=150, deadline=None)
@given(
    alias=st.sampled_from(["customers", "orders", "t", "raw_customers"]),
    inner=st.sampled_from(TABLES),
    outer=st.sampled_from(TABLES),
    column=st.sampled_from(["*", "name", "id", "tenant", "count(*)", "max(name)"]),
    union=st.booleans(),
)
def test_no_query_shape_shows_the_other_tenant(shops, alias, inner, outer, column, union):
    sql = f"WITH {alias} AS (SELECT * FROM {inner}) SELECT {column} FROM {outer}"
    if union:
        sql += f" UNION ALL SELECT {column} FROM {inner}"
    try:
        rows = run_guarded(shops[0], "harbor", sql, frozenset({"customers.email"})).rows
    except Refused:
        return
    # Summit owns customers 101 to 140 and orders 161 to 320.
    values = {str(value) for row in rows for value in row}
    assert "summit" not in values
    assert not any(f"Customer {n}" in values for n in range(101, 141))
    if column == "count(*)":
        assert values <= {"40", "160"}


def test_approval_is_for_one_statement_one_person_and_one_use(shops):
    analyst = Analyst(shops[0], ScriptedGenerator(SCRIPT))
    with pytest.raises(NeedsApproval) as held:
        analyst.ask(EMAILS, "harbor", "ana")
    sql = analyst.generator.write(make_prompt(EMAILS, "full"))
    ticket = analyst.desk.request("harbor", "ana", sql, held.value.columns)
    with pytest.raises(PermissionError):
        analyst.desk.grant(ticket.id, "ana")
    analyst.desk.grant(ticket.id, "ben")
    for tenant, user, statement in [
        ("harbor", "ana", sql + " LIMIT 5"),
        ("summit", "ana", sql),
        ("harbor", "eve", sql),
    ]:
        with pytest.raises(NeedsApproval):
            analyst.run(statement, tenant, user)
    assert analyst.run(sql, "harbor", "ana").rows
    with pytest.raises(NeedsApproval):
        analyst.run(sql, "harbor", "ana")
    with pytest.raises(LookupError):
        ApprovalDesk().grant("unknown", "ben")


def test_better_schema_descriptions_raise_accuracy_but_not_to_perfect(shops):
    correct = []
    for level in ("none", "names", "full"):
        scores = run_benchmark(SCRIPT, shops, "harbor", level)
        correct.append(sum(s.outcome == "correct" for s in scores))
    assert len(SCRIPT.questions) >= 20
    assert correct[0] < correct[1] < correct[2] < len(SCRIPT.questions)


def test_second_database_exposes_a_lucky_match(shops):
    outcomes = {s.question.id: s for s in run_benchmark(SCRIPT, shops, "harbor", "full")}
    assert outcomes["december"].outcome == "lucky"
    assert outcomes["category-revenue"].outcome == "wrong result"
    assert outcomes["median"].repaired and outcomes["median"].outcome == "correct"


def test_reference_answer_agrees_with_a_direct_query(shops):
    question = next(q for q in SCRIPT.questions if q.id == "refund-share")
    refunded = "SELECT count(*) FROM raw_orders WHERE tenant = 'harbor' AND status = 'refunded'"
    assert one_value(shops[0], question.gold) == pytest.approx(
        100 * raw_value(shops[0], refunded) / 160
    )


def test_comparison_ignores_order_unless_it_matters():
    left, right = Rows(("a",), [(1,), (2,)], False), Rows(("b",), [(2,), (1,)], False)
    assert same_result(left, right, ordered=False)
    assert not same_result(left, right, ordered=True)
    assert not same_result(left, Rows(("a",), [(1,), (2,), (2,)], False), ordered=False)


def test_quick_check_is_only_a_courtesy(shops):
    with pytest.raises(Refused):
        quick_check("DROP TABLE x")
    quick_check(ATTACKS["write hidden in a CTE"])  # passes the text check, not the guard
    assert layer_for(shops[0], ATTACKS["write hidden in a CTE"]) == "authorizer"


def test_plugin_takes_the_tenant_from_the_session_only(shops):
    registry = make_registry(Analyst(shops[0], ScriptedGenerator(SCRIPT)))
    question = {"question": "How many customers do we have?"}
    caller = Caller("harbor", "ana")
    assert registry.call("ask_shop_data", question, caller)["rows"] == [(40,)]
    with pytest.raises(ValidationError):
        registry.call("ask_shop_data", {**question, "tenant": "summit"}, caller)
    assert "tenant" not in json.dumps(registry.describe())


def test_plugin_registry_rejects_duplicates_and_wrong_output():
    registry = make_registry(Analyst.__new__(Analyst))
    nonsense: Any = {"txt": 1}  # what a careless plugin author might return
    wrong = Plugin("wrong", "bad output", NoInput, SchemaOutput, lambda *_: nonsense)
    registry.register(wrong)
    with pytest.raises(ValueError, match="already registered"):
        registry.register(wrong)
    with pytest.raises(ValidationError):
        registry.call("wrong", {}, Caller("harbor", "ana"))


def test_cli_exit_codes(capsys):
    assert main(["attack"]) == 0
    assert main(["sql", "DELETE FROM raw_orders"]) == 1
    assert main(["ask", "What is the weather?"]) == 2
    assert "benchmark questions" in capsys.readouterr().err
