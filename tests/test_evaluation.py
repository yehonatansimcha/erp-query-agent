"""The grader accepts right answers and rejects wrong ones. No real model is involved."""

import dataclasses
import functools
import json

import pytest

from erp_agent.agent import run_agent
from erp_agent.llm import ProviderError
from evaluation import run as run_module
from evaluation.grading import _compare_largest, failure_type, is_correct
from evaluation.questions import QUESTIONS
from evaluation.stats import compare, days_needed, summarize, wilson
from tests.scripted import ScriptedModel, call, say, solve

BY_ID = {question.id: question for question in QUESTIONS}
WITH_SQL = [(q, i) for q in QUESTIONS for i in range(len(q.sql))]


def answer_with(database, question, sql, extra=""):
    """Answer a question with a given query, the way a perfect model would write it."""
    rows = database.select(sql)["rows"]
    numbers = " ".join(str(v) for v in rows[0]) if len(rows) == 1 else "ראו טבלה."
    text = f"[[ANSWER]]\n{' '.join(question.says)} {numbers}\n{extra}"
    script = solve(sql, sorted(database.tables_used(sql)), text)
    return run_agent(question.text, ScriptedModel(script), database)


def test_the_set_matches_the_guidelines():
    assert len(QUESTIONS) >= 30
    assert len({q.id for q in QUESTIONS}) == len({q.text for q in QUESTIONS}) == len(QUESTIONS)
    assert {q.kind for q in QUESTIONS} == {"regular", "edge", "no_answer"}


@pytest.mark.parametrize(("question", "index"), WITH_SQL, ids=lambda v: getattr(v, "id", str(v)))
def test_reference_query_passes_and_a_changed_one_fails(database, question, index):
    sql = question.sql[index]
    result = database.select(sql)
    assert result["rows"] and not result["truncated"]
    good = answer_with(database, question, sql, "הנחה: כמו בשאילתה.")
    assert is_correct(question, good, database) == (True, "")

    wrong = dataclasses.replace(question, sql=("SELECT 'zzz', -5.5 FROM Orders LIMIT 1",))
    assert not is_correct(wrong, good, database)[0]
    if question.assumption:
        silent = answer_with(database, question, sql)
        assert is_correct(question, silent, database)[1] == "the assumption is not stated"


def test_extra_missing_and_reordered_rows_fail(database):
    top = BY_ID["R06"]
    for sql in (
        top.sql[0].replace("LIMIT 5", "LIMIT 6"),
        top.sql[0].replace("LIMIT 5", "LIMIT 4"),
        f"SELECT * FROM ({top.sql[0]}) ORDER BY 2",
    ):
        assert not is_correct(top, answer_with(database, top, sql), database)[0]


def test_every_question_that_accepts_an_answer_has_a_reference():
    assert [q.id for q in QUESTIONS if "ANSWER" in q.statuses and not q.sql] == []


def test_big_customers_can_be_any_number_of_the_largest(database, monkeypatch):
    # Each reference takes about half a second and is needed many times here.
    monkeypatch.setattr(database, "select", functools.cache(database.select))
    question = BY_ID["E11"]
    note = "הנחה: לקוח גדול לפי המדד בשאילתה."
    for sql in question.sql:
        for count in (2, 5, 10, 50):
            shorter = sql.replace("LIMIT 50", f"LIMIT {count}")
            turn = answer_with(database, question, shorter, note)
            assert is_correct(question, turn, database) == (True, "")
        backwards = f"SELECT * FROM ({sql.replace('LIMIT 50', 'LIMIT 10')}) ORDER BY 2"
        assert is_correct(question, answer_with(database, question, backwards, note), database)[0]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("LIMIT 50", "LIMIT 5 OFFSET 1"),  # the largest customer is missing
        ("DESC LIMIT 50", "LIMIT 5"),  # the smallest customers
        ("LIMIT 50", "LIMIT 1"),  # one customer, but the question asks for several
        ("(1 - d.Discount)", "1.17"),  # wrong amounts
        ("GROUP BY c.CustomerID", "GROUP BY c.Country"),  # not customers
        ("SELECT c.CompanyName,", "SELECT c.CustomerID || '?',"),  # no names
    ],
)
def test_wrong_big_customers_fail(database, old, new):
    question = BY_ID["E11"]
    assert old in question.sql[0]
    sql = question.sql[0].replace(old, new)
    if "LIMIT 50" in sql:
        sql = sql.replace("LIMIT 50", "LIMIT 5")
    turn = answer_with(database, question, sql, "הנחה: לפי הכנסות.")
    assert not is_correct(question, turn, database)[0]


def test_big_customers_may_be_answered_with_a_question(database):
    question = BY_ID["E11"]
    model = ScriptedModel([say("[[CLARIFY]] גדולים לפי הכנסות או לפי מספר הזמנות?")])
    turn = run_agent(question.text, model, database)
    assert is_correct(question, turn, database) == (True, "")


def test_ties_for_the_last_place_are_interchangeable():
    ranking = [["a", 9], ["b", 5], ["c", 5], ["d", 1]]
    assert _compare_largest(ranking, [["a", 9], ["b", 5]]) == ""
    assert _compare_largest(ranking, [["c", 5], ["a", 9]]) == ""
    assert _compare_largest(ranking, [["b", 5], ["c", 5]]) != ""
    assert _compare_largest(ranking, [["a", 9], ["a", 9]]) != ""


def test_merging_two_customers_with_one_name_fails(database):
    question = BY_ID["E03"]
    merged = question.sql[0].replace("GROUP BY c.CustomerID", "GROUP BY c.CompanyName")
    assert not is_correct(question, answer_with(database, question, merged), database)[0]


def test_full_ranking_is_fine_when_only_the_top_was_asked(database):
    question = BY_ID["R16"]
    sql = question.sql[0].replace(" LIMIT 1", "")
    value = database.select(sql)["rows"][0][1]
    script = solve(sql, sorted(database.tables_used(sql)), f"[[ANSWER]] Beverages {value}")
    turn = run_agent(question.text, ScriptedModel(script), database)
    assert is_correct(question, turn, database) == (True, "")


def test_one_row_answer_must_be_in_the_sentence(database):
    question = BY_ID["R02"]
    script = solve(question.sql[0], ["Orders"], "[[ANSWER]] ראו טבלה.")
    turn = run_agent(question.text, ScriptedModel(script), database)
    assert "does not state" in is_correct(question, turn, database)[1]


@pytest.mark.parametrize(
    "question", [q for q in QUESTIONS if q.kind == "no_answer"], ids=lambda q: q.id
)
def test_no_answer_questions(database, question):
    right = run_agent(
        question.text, ScriptedModel([say(f"[[{question.statuses[0]}]] אין מידע כזה.")]), database
    )
    assert is_correct(question, right, database)[0]
    invented = run_agent(
        question.text, ScriptedModel([say("[[ANSWER]] 77777"), say("[[ANSWER]] 77777")]), database
    )
    assert not is_correct(question, invented, database)[0]
    assert failure_type(question, invented) == "invented_answer"


def test_failure_types(database):
    question = BY_ID["R02"]
    lazy = run_agent("?", ScriptedModel([say("[[ANSWER]] לא יודע")]), database)
    looked = run_agent("?", ScriptedModel([call("list_tables"), say("[[ANSWER]] ?")]), database)
    wrong = answer_with(database, question, "SELECT COUNT(*) FROM Shippers")
    kinds = [failure_type(question, turn) for turn in (lazy, looked, wrong)]
    assert kinds == ["no_tool_call", "wrong_tool", "wrong_argument"]


def test_wilson_matches_the_values_in_lesson_7():
    assert [round(x, 2) for x in wilson(5, 6)] == [0.44, 0.97]
    assert [round(x, 2) for x in wilson(45, 50)] == [0.79, 0.96]
    assert round(wilson(0, 6)[1], 2) == 0.39


def records(correct, runs):
    return [
        {"kind": "regular", "correct": i < correct, "failure": None if i < correct else "wrong_tool",
         "requests": 6, "tokens": 9000}
        for i in range(runs)
    ]  # fmt: skip


def test_comparison_wording_and_budget():
    close = {"a": summarize(records(30, 38)), "b": summarize(records(33, 38))}
    text = compare(close)[0]
    assert "חופפים" in text and "אי אפשר לקבוע" in text and "אין הבדל" not in text
    far = {"a": summarize(records(5, 38)), "b": summarize(records(36, 38))}
    assert "b טוב יותר מ-a" in compare(far)[0]
    assert days_needed(close["a"], 100, None) == 3  # 38 * 6 = 228 requests
    assert days_needed(close["a"], 100, 100_000) == 4  # 342,000 tokens
    assert days_needed(close["a"], None, None) is None


def test_run_saves_stops_at_the_quota_and_continues(database, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(run_module.time, "sleep", lambda _: None)
    quota = {"left": 5}

    class Limited(ScriptedModel):
        def __init__(self, config):
            super().__init__([say("[[NO_DATA]] אין מידע.")] * 9)
            self.config = config

        def complete(self, messages, tools):
            if not quota["left"]:
                raise ProviderError("rate_limit")
            quota["left"] -= 1
            return super().complete(messages, tools)

    monkeypatch.setattr(run_module, "ChatModel", Limited)
    model_id = next(iter(run_module.load_models()))
    assert run_module.run_model(model_id, tmp_path, database) is False
    assert "חלקי" in run_module.report(tmp_path)
    quota["left"] = 999
    assert run_module.run_model(model_id, tmp_path, database) is True
    lines = (tmp_path / f"{model_id}.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["question_id"] for line in lines] == [q.id for q in QUESTIONS]
    assert "חלקי" not in run_module.report(tmp_path)
    monkeypatch.setattr(run_module, "SYSTEM_PROMPT", "changed")
    with pytest.raises(SystemExit):
        run_module.report(tmp_path)
