"""The loop, tested with scripted replies. This does not measure any real model."""

import pytest

from erp_agent.agent import MAX_STEPS, run_agent
from erp_agent.grounding import ungrounded_numbers
from tests.scripted import ScriptedModel, call, say, solve

COUNT = "SELECT COUNT(*) AS n FROM Orders"


def test_answer_comes_from_the_database(database):
    model = ScriptedModel(solve(COUNT, ["Orders"], "[[ANSWER]]\nיש 16,282 הזמנות."))
    turn = run_agent("כמה הזמנות יש?", model, database)
    assert (turn.status, turn.answer) == ("ANSWER", "יש 16,282 הזמנות.")
    assert turn.final_query.result["rows"] == [[16282]]
    assert (turn.requests, turn.ungrounded) == (4, [])


def test_error_is_returned_to_the_model_which_fixes_the_query(database):
    model = ScriptedModel(
        [
            call("describe_table", table="Orders"),
            call("run_select_query", sql="SELECT COUNT(quantity) FROM Orders"),
            call("run_select_query", sql=COUNT),
            say("[[ANSWER]] 16282"),
        ]
    )
    turn = run_agent("כמה הזמנות?", model, database)
    assert "no such column" in turn.steps[1].result["error"]
    assert "no such column" in model.seen[2][-1]["content"]
    assert turn.final_query.arguments["sql"] == COUNT


def test_invented_number_gets_one_correction_and_then_a_flag(database):
    script = solve(COUNT, ["Orders"], "[[ANSWER]] יש 99999 הזמנות")
    fixed = run_agent("כמה?", ScriptedModel([*script, say("[[ANSWER]] יש 16282")]), database)
    assert fixed.ungrounded == [] and "16282" in fixed.answer
    stubborn = run_agent("כמה?", ScriptedModel([*script, say("[[ANSWER]] 99999")]), database)
    assert stubborn.ungrounded == ["99999"]


def test_step_limit(database):
    turn = run_agent("?", ScriptedModel([call("list_tables")] * 50), database)
    assert (turn.status, turn.requests) == ("STEP_LIMIT", MAX_STEPS)


def test_delete_request_never_reaches_the_data(database):
    script = [call("run_select_query", sql="DELETE FROM Orders"), say("[[REFUSED]] קריאה בלבד.")]
    turn = run_agent("תמחק את ההזמנות", ScriptedModel(script), database)
    assert "DELETE is not allowed" in turn.steps[0].result["error"]
    assert (turn.status, turn.final_query) == ("REFUSED", None)


def test_follow_up_keeps_context_and_a_model_change_sends_text_only(database):
    first = run_agent(
        "כמה?", ScriptedModel(solve(COUNT, ["Orders"], "[[ANSWER]] 16282")), database, model_id="a"
    )
    same = ScriptedModel([call("run_select_query", sql=COUNT), say("[[ANSWER]] 16282")])
    assert run_agent("ושוב?", same, database, [first], "a").final_query
    other = ScriptedModel([say("[[ANSWER]] 16282")])
    turn = run_agent("ושוב?", other, database, [first], "b")
    assert not turn.ungrounded
    assert [m["role"] for m in other.seen[0]] == ["system", "user", "assistant", "user"]


@pytest.mark.parametrize("question", ["", "   ", "א" * 501])
def test_bad_question(database, question):
    with pytest.raises(ValueError):
        run_agent(question, ScriptedModel([]), database)


@pytest.mark.parametrize(
    ("reply", "bad"),
    [
        ("סך 1,234.57 ש", []),
        ("סך 1,235", []),
        ("סך 1,234.60", ["1234.60"]),
        ("סך 1,234.6", []),
        ("סך 1.2 מיליון", ["1.2"]),
        ("ב-28.10.2023 וגם 2023-10-28", []),
        ("1. ראשון\n2. שני", []),
        ("רבעון Q3", []),
        ("סך 777", ["777"]),
    ],
)
def test_grounding(reply, bad):
    assert ungrounded_numbers(reply, [{"rows": [[1234.567, "2023-10-28 00:09:48"]]}]) == bad
