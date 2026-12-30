"""Streamlit chat for the ERP agent.  Run:  streamlit run app.py"""

import logging
import os

import streamlit as st

from data.download import ensure_database
from erp_agent.agent import MAX_QUESTION_CHARS, Turn, run_agent
from erp_agent.config import load_models
from erp_agent.db import Database
from erp_agent.llm import ChatModel, ProviderError
from erp_agent.ui import (
    ERRORS,
    EXAMPLE_ICONS,
    EXAMPLES,
    HERO_HTML,
    RTL_CSS,
    STATUS_BADGES,
    STYLE_CSS,
    TOOL_LABELS,
    TOPLINE_HTML,
    add_commas,
    bar_chart,
    number_formats,
    safe_markdown,
    tables_html,
    to_csv,
    to_frame,
)

log = logging.getLogger("erp_agent")
USER_AVATAR = ":material/person:"
AGENT_AVATAR = ":material/database_search:"


@st.cache_resource(show_spinner="מכין את מסד הנתונים. בפעם הראשונה זה לוקח כמה שניות.")
def get_database() -> Database:
    """Download the database once per server and share it between users."""
    return Database(ensure_database())


def copy_secrets_to_env() -> None:
    """Make Streamlit Cloud secrets available the same way as a local .env."""
    try:
        for name, value in st.secrets.items():
            if isinstance(value, str):
                os.environ.setdefault(name, value)
    except FileNotFoundError:
        pass  # local run: the keys come from .env


def show_steps(turn: Turn) -> None:
    """Show which tools ran, with which arguments, and what they returned."""
    if not turn.steps:
        return
    with st.expander(f"הצעדים של הסוכן ({len(turn.steps)})", icon=":material/account_tree:"):
        for number, step in enumerate(turn.steps, start=1):
            failed = " · שגיאה" if "error" in step.result else ""
            st.markdown(f"**{number}. {TOOL_LABELS.get(step.tool, 'כלי לא מוכר')}**{failed}")
            st.caption("ארגומנטים")
            st.json({"tool": step.tool, "arguments": step.arguments}, expanded=True)
            st.caption("מה הכלי החזיר")
            st.json(step.result, expanded="error" in step.result)


def show_result(turn: Turn, key: str) -> None:
    """Show the table, chart, CSV button and SQL of the query behind the answer."""
    query = turn.final_query
    if turn.status != "ANSWER" or query is None:
        return
    result = query.result
    if result["rows"]:
        columns = {
            name: st.column_config.NumberColumn(format=text)
            for name, text in number_formats(result).items()
        }
        st.dataframe(to_frame(result), hide_index=True, width="stretch", column_config=columns)
        if result["truncated"]:
            st.caption(f"מוצגות {result['row_count']} השורות הראשונות. יש במסד שורות נוספות.")
        chart = bar_chart(result)
        if chart is not None:
            st.altair_chart(chart, width="stretch")
        st.download_button(
            "הורדה כ-CSV",
            to_csv(result),
            "result.csv",
            "text/csv",
            key=f"csv-{key}",
            icon=":material/download:",
        )
    with st.expander("SQL שהורץ", icon=":material/code:"):
        st.code(query.arguments["sql"], language="sql", wrap_lines=True)


def show_question(question: str) -> None:
    """Show what the user asked."""
    with st.chat_message("user", avatar=USER_AVATAR):
        st.markdown(safe_markdown(question))


def show_turn(turn: Turn, error: str | None, key: str) -> None:
    """Show one question and its answer or error."""
    show_question(turn.question)
    with st.chat_message("assistant", avatar=AGENT_AVATAR):
        if error:
            st.error(ERRORS[error])
        else:
            if turn.status in STATUS_BADGES:
                text, icon, color = STATUS_BADGES[turn.status]
                st.badge(text, icon=icon, color=color)
            results = [s.result for s in turn.steps if "rows" in s.result]
            st.markdown(safe_markdown(add_commas(turn.answer, results)))
            if turn.ungrounded:
                numbers = safe_markdown(add_commas(", ".join(turn.ungrounded), results))
                st.warning(f"המספרים האלה לא נמצאו בתוצאות מהמסד, אל תסתמכו עליהם: {numbers}")
            show_result(turn, key)
        show_steps(turn)


def answer(question: str, model_id: str) -> tuple[Turn, str | None]:
    """Run the agent and turn every failure into a message key from ERRORS."""
    steps = []
    with st.status("הסוכן עובד על השאלה…", expanded=False) as status:

        def on_step(step) -> None:
            steps.append(step)
            status.update(label=f"צעד {len(steps)}: {TOOL_LABELS.get(step.tool, 'כלי לא מוכר')}")

        def on_wait(seconds: float) -> None:
            status.update(label=f"ממתין לספק המודל, עד {max(1, round(seconds))} שניות…")

        history = [turn for turn, error in st.session_state.turns if not error]
        try:
            model = ChatModel(models[model_id], on_wait=on_wait)
            turn = run_agent(question, model, get_database(), history, model_id, on_step)
            return turn, "step_limit" if turn.status == "STEP_LIMIT" else None
        except ProviderError as exc:
            log.warning("Provider error: %s", exc.kind)
            return Turn(question, model_id, steps=steps), exc.kind
        except Exception:  # the user sees a clear message; the details go to the server log
            log.exception("Unexpected error")
            return Turn(question, model_id, steps=steps), "unexpected"


st.set_page_config(page_title="שאלות למערכת ה-ERP", page_icon="📊", layout="centered")
st.markdown(RTL_CSS + STYLE_CSS, unsafe_allow_html=True)
copy_secrets_to_env()
models = load_models()
st.session_state.setdefault("turns", [])

with st.sidebar:
    if st.button("שיחה חדשה", type="primary", icon=":material/add:", width="stretch"):
        st.session_state.turns = []
    chosen = st.selectbox("מודל", list(models), format_func=lambda key: models[key].label)
    st.subheader("הטבלאות במסד")
    try:
        st.markdown(tables_html(get_database().table_names()), unsafe_allow_html=True)
    except Exception:
        log.exception("Database is not available")
        st.error("מסד הנתונים לא זמין כרגע. רעננו את העמוד בעוד רגע.")
        st.stop()

question = st.chat_input("לדוגמה: כמה הזמנות היו בשנת 2022?", max_chars=MAX_QUESTION_CHARS)
opening = st.empty()
if st.session_state.turns:
    st.markdown(TOPLINE_HTML, unsafe_allow_html=True)
else:
    with opening.container():
        st.markdown(HERO_HTML, unsafe_allow_html=True)
        st.markdown("**אפשר להתחיל מאחת השאלות האלה**")
        rows = [st.columns(2), st.columns(2), st.columns(1)]
        places = [place for row in rows for place in row]
        cards = zip(places, EXAMPLES, EXAMPLE_ICONS, strict=True)
        for index, (place, example, icon) in enumerate(cards):
            clicked = place.button(
                example, key=f"example-{index}", icon=f":material/{icon}:", width="stretch"
            )
            if clicked and not question:
                question = example

for index, (past_turn, past_error) in enumerate(st.session_state.turns):
    show_turn(past_turn, past_error, str(index))

if question and question.strip():
    question = question.strip()
    if not st.session_state.turns:  # the opening screen is only for an empty conversation
        opening.markdown(TOPLINE_HTML, unsafe_allow_html=True)
    show_question(question)  # before the agent starts, so the user sees what is being answered
    with st.chat_message("assistant", avatar=AGENT_AVATAR):
        finished = answer(question, chosen)
    st.session_state.turns.append(finished)
    st.rerun()
