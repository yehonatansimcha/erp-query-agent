"""The app, run headless against the local fake provider."""

import json

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from erp_agent import config
from erp_agent.ui import (
    EXAMPLES,
    add_commas,
    bar_chart,
    number_formats,
    safe_markdown,
    tables_html,
    to_csv,
    to_frame,
)
from tests import fake_provider


@pytest.fixture
def app(tmp_path, monkeypatch, database):
    server, url = fake_provider.start()
    data = json.loads(config.CONFIG_PATH.read_text(encoding="utf-8"))
    for provider in data["providers"].values():
        provider.update(base_url=url, api_key_env="FAKE_KEY")
    path = tmp_path / "models.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(config.load_models, "__defaults__", (path,))
    monkeypatch.setenv("FAKE_KEY", "test")
    yield AppTest.from_file("../app.py", default_timeout=30).run()
    server.shutdown()


def page_text(app):
    return " ".join(
        str(e.value) for kind in ("markdown", "error", "warning") for e in app.get(kind)
    )


def test_first_screen(app):
    assert not app.exception
    labels = [button.label for button in app.button]
    assert "שיחה חדשה" in labels
    assert 3 <= len(set(labels) & set(EXAMPLES)) <= 5
    assert len(app.selectbox[0].options) >= 2
    assert "Order Details" in page_text(app)


def test_example_button_gives_summary_table_sql_steps_and_csv(app):
    next(b for b in app.button if b.label == EXAMPLES[0]).click().run()
    assert not app.exception
    assert "United Package עם 5,486" in page_text(app)
    assert app.dataframe[0].value.iloc[0].tolist() == ["United Package", 5486]
    labels = [expander.label for expander in app.expander]
    assert "SQL שהורץ" in labels and "הצעדים של הסוכן (4)" in labels
    assert "SELECT" in app.code[0].value
    assert len(app.get("download_button")) == 1
    next(b for b in app.button if b.label == "שיחה חדשה").click().run()
    assert len(app.chat_message) == 0


@pytest.mark.parametrize("from_example", [True, False])
def test_question_is_on_screen_while_the_agent_works(app, monkeypatch, from_example):
    # st.stop() freezes the page at the moment the agent starts working.
    monkeypatch.setattr("erp_agent.agent.run_agent", lambda *_: st.stop())
    if from_example:
        next(b for b in app.button if b.label == EXAMPLES[0]).click().run()
    else:
        app.chat_input[0].set_value(EXAMPLES[0]).run()
    assert [message.name for message in app.chat_message] == ["user", "assistant"]
    assert app.chat_message[0].markdown[0].value == EXAMPLES[0]
    assert len(app.status) == 1
    assert not {button.label for button in app.button} & set(EXAMPLES)


def test_question_appears_once_after_the_answer(app):
    for count in (1, 2):
        app.chat_input[0].set_value("מה הרווח?").run()
        assert page_text(app).count("מה הרווח?") == count
        assert len(app.chat_message) == 2 * count


def test_amounts_have_commas_in_the_sentence_and_the_table(app):
    app.chat_input[0].set_value("מה היו ההכנסות ב-2022?").run()
    assert not app.exception and not app.warning
    assert "ההכנסות בשנת 2022 היו 39,742,066.18." in page_text(app)
    assert "%,.2f" in app.dataframe[0].proto.columns
    assert app.dataframe[0].value.iloc[0, 0] == 39742066.18


def test_no_data_shows_no_table(app):
    app.chat_input[0].set_value("מה הרווח?").run()
    assert "אין במסד עלות מוצר" in page_text(app)
    assert len(app.dataframe) == 0


@pytest.mark.parametrize(("question", "text"), [("429", "למגבלת הבקשות"), ("500", "החזיר שגיאה")])
def test_failures_are_clear_and_leak_nothing(app, question, text):
    app.chat_input[0].set_value(question).run()
    assert not app.exception
    assert text in app.error[0].value
    assert "secret internal" not in page_text(app)


def test_missing_key(app, monkeypatch):
    monkeypatch.delenv("FAKE_KEY")
    app.chat_input[0].set_value("משלח").run()
    assert "לא הוגדר מפתח" in app.error[0].value


def test_model_text_cannot_load_images_or_links():
    assert "![" not in safe_markdown("![x](http://evil/?d=1)").replace("\\", "") or (
        "\\[" in safe_markdown("![x](http://evil/?d=1)")
    )
    assert safe_markdown("$5 ו-$6") == "\\$5 ו-\\$6"


RESULT = {
    "columns": ["שם", "סכום"],
    "rows": [["=1+1", 5], ["b", -3]],
    "row_count": 2,
    "truncated": False,
}


def test_csv_opens_in_excel_and_blocks_formulas():
    text = to_csv(RESULT).decode("utf-8")
    assert text.startswith("\ufeffשם,סכום") and "'=1+1,5" in text and "b,-3" in text


def test_chart_only_for_simple_results():
    good = {**RESULT, "rows": [["a", 5], ["b", 3]]}
    assert bar_chart(good) is not None
    assert bar_chart(RESULT) is None  # negative
    assert bar_chart({**good, "rows": [["a", 5]]}) is None
    assert bar_chart({**good, "columns": ["שם", "CustomerID"]}) is None
    with_id = {
        **good,
        "columns": ["שם", "מזהה לקוח", "סכום"],
        "rows": [["a", "A1", 5], ["b", "B1", 3]],
    }
    assert bar_chart(with_id).to_dict()["encoding"]["x"]["title"] == "סכום"
    assert list(to_frame({**good, "columns": ["x", "x"]}).columns) == ["x", "x (2)"]


def test_table_list_shows_names_as_text():
    shown = tables_html(["Orders", "<b>x</b>"])
    assert "הזמנות" in shown and "Orders" in shown and "<b>" not in shown


ORDERS = {
    "columns": ["מספר הזמנה", "שנה", "לקוח", "מספר הזמנות", "הכנסות שנה קודמת", "OrderID"],
    "rows": [[10248, 2022, "Val2", 12345, 1234567.5, 11077], [10249, 2023, "IT", 7, None, 11078]],
    "row_count": 2,
    "truncated": False,
}


def test_only_amounts_and_counts_get_a_format_with_commas():
    assert number_formats(ORDERS) == {"מספר הזמנות": "%,.0f", "הכנסות שנה קודמת": "%,.1f"}


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("הכנסות: 1234567.5", "הכנסות: 1,234,567.5"),
        ("סכום של -1234.56", "סכום של -1,234.56"),
        ("היו 12345 הזמנות ב-2022", "היו 12,345 הזמנות ב-2022"),
        ("כ-1234568 בערך", "כ-1,234,568 בערך"),  # rounded by the model
        ("הזמנה 10248", "הזמנה 10248"),  # an ID
        ("הזמנה 99999", "הזמנה 99999"),  # not a known amount
        ("מ-2023-07-01 עד 30.09.2023", "מ-2023-07-01 עד 30.09.2023"),
        ("1,234,567.5 ועוד 7", "1,234,567.5 ועוד 7"),
    ],
)
def test_commas_in_a_sentence(text, shown):
    assert add_commas(text, [ORDERS]) == shown
