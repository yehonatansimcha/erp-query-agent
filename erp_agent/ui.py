"""Pure helpers for the app: texts, safe rendering, CSV and the optional chart."""

import csv
import html
import io
import re

import altair as alt
import pandas as pd

from erp_agent.grounding import DATE, NUMBER, matches

EXAMPLES = [
    "כמה הזמנות שלח כל משלח?",
    "איזו קטגוריית מוצרים מכרה הכי הרבה?",
    "מי חמשת הלקוחות עם הכי הרבה הכנסות בשנה האחרונה שיש במסד?",
    "מה היו ההכנסות ברבעון האחרון?",
    "מה שולי הרווח לכל מוצר?",
]

# One icon for each question in EXAMPLES, in the same order.
EXAMPLE_ICONS = ["local_shipping", "category", "groups", "calendar_month", "percent"]

TABLE_LABELS = {
    "Categories": "קטגוריות מוצרים",
    "CustomerCustomerDemo": "שיוך לקוחות לסוגים (ריקה)",
    "CustomerDemographics": "סוגי לקוחות (ריקה)",
    "Customers": "לקוחות",
    "EmployeeTerritories": "אזורים של כל עובד",
    "Employees": "עובדים",
    "Order Details": "שורות הזמנה: מוצר, כמות, מחיר והנחה",
    "Orders": "הזמנות: לקוח, תאריכים, משלח ודמי משלוח",
    "Products": "מוצרים, מחיר מחירון ומלאי",
    "Regions": "אזורי מכירה",
    "Shippers": "משלחים",
    "Suppliers": "ספקים",
    "Territories": "טריטוריות",
}

# Shown above a reply that is not a regular answer: text, icon, color.
STATUS_BADGES = {
    "NO_DATA": ("המידע לא נמצא במסד", ":material/search_off:", "orange"),
    "CLARIFY": ("צריך הבהרה", ":material/help:", "blue"),
    "REFUSED": ("הבקשה נדחתה", ":material/block:", "red"),
}

TOOL_LABELS = {
    "list_tables": "רשימת הטבלאות",
    "describe_table": "מבנה טבלה",
    "run_select_query": "הרצת שאילתה",
}

ERRORS = {
    "rate_limit": "הגענו למגבלת הבקשות של המודל. נסו שוב בעוד דקה, או בחרו מודל אחר בסרגל הצד.",
    "missing_key": "לא הוגדר מפתח API למודל הזה. בחרו מודל אחר, או הגדירו את המפתח לפי ה-README.",
    "bad_key": "ספק המודל דחה את מפתח ה-API. בדקו שהמפתח תקין, או בחרו מודל אחר.",
    "bad_model": "המודל הזה לא זמין אצל הספק. בחרו מודל אחר בסרגל הצד.",
    "connection": "אין כרגע חיבור לספק המודל. נסו שוב בעוד רגע.",
    "bad_tool_call": "המודל לא הצליח להפעיל את הכלים. נסחו את השאלה אחרת, או בחרו מודל אחר.",
    "provider": "ספק המודל החזיר שגיאה. נסו שוב, או בחרו מודל אחר.",
    "step_limit": "הסוכן לא הגיע לתשובה במספר הצעדים המותר. נסו לנסח שאלה ממוקדת יותר.",
    "unexpected": "משהו השתבש. נסו שוב, או התחילו שיחה חדשה.",
}

RTL_CSS = """
<style>
/* Streamlit sets the direction on inner elements too, so the rule must cover them all.
   The page frame is left alone: flipping it breaks the closed sidebar on phones. */
:is([data-testid="stMainBlockContainer"], [data-testid="stSidebarContent"],
[data-testid="stBottom"]) * {
  direction: rtl !important;
}
[data-testid="stMarkdownContainer"], [data-testid="stCaptionContainer"] { text-align: right; }
button [data-testid="stMarkdownContainer"] { text-align: center; }
[data-testid="stChatInput"] textarea { text-align: right; }
/* SQL, JSON, tables and charts keep their normal direction. */
:is([data-testid="stCode"], [data-testid="stJson"], [data-testid="stDataFrame"],
[data-testid="stVegaLiteChart"], [data-testid="stMarkdownContainer"] code),
:is([data-testid="stCode"], [data-testid="stJson"], [data-testid="stDataFrame"],
[data-testid="stVegaLiteChart"]) * {
  direction: ltr !important;
  text-align: left;
}
</style>
"""

# Colors and fonts are in .streamlit/config.toml. This is only what the theme cannot set.
STYLE_CSS = """
<style>
[data-testid="stMainBlockContainer"] { max-width: 860px; padding-top: 3.5rem; }
[data-testid="stBottomBlockContainer"] { max-width: 860px; }

/* Opening banner */
.hero { background: #2b3fd1; color: #fff; border-radius: 1.25rem; padding: 2.25rem 2rem;
  margin-bottom: 2rem; }
.hero .title { font-size: clamp(1.8rem, 5vw, 2.6rem); font-weight: 700; line-height: 1.15; }
.hero .lead { font-size: 1.1rem; margin: .75rem 0 1.25rem; max-width: 34rem; }
.hero .facts { display: flex; flex-wrap: wrap; gap: .5rem; }
.hero .facts span { background: #1c2a94; border-radius: 99px; padding: .3rem .9rem; }
.hero .facts span:first-child { background: #ffd23f; color: #15193a; font-weight: 500; }
.topline { font-weight: 600; font-size: 1.15rem; padding-bottom: .75rem;
  margin-bottom: 1.25rem; border-bottom: 1px solid #d9dcf3; }

/* Example questions as cards */
[class*="st-key-example-"] button { min-height: 4.5rem; justify-content: flex-start;
  padding: .9rem 1.1rem; background: #f2f3fd; border-color: transparent; }
[class*="st-key-example-"] button:hover { border-color: #2b3fd1; background: #fff; }
[class*="st-key-example-"] button > div { justify-content: flex-start; gap: .75rem; }
[class*="st-key-example-"] button [data-testid="stMarkdownContainer"] { text-align: right; }
[class*="st-key-example-"] button [data-testid="stMarkdownContainer"] * {
  white-space: normal; }
[class*="st-key-example-"] button [data-testid="stIconMaterial"] {
  color: #2b3fd1; font-size: 1.6rem; }

/* The question is a filled bubble, the reply is a plain card */
[data-testid="stChatMessage"] { padding: 1.1rem 1.25rem; border-radius: 1rem; }
[data-testid="stChatMessage"]:has([aria-label="Chat message from user"]) {
  background: #e6e9fc; font-weight: 500; }
[data-testid="stChatMessage"]:has([aria-label="Chat message from assistant"]) {
  background: #fff; border: 1px solid #d9dcf3; }

/* Sidebar */
[data-testid="stSidebarContent"] [data-testid="stBaseButton-primary"],
[data-testid="stSidebarContent"] [data-testid="stBaseButton-primary"] * {
  color: #15193a; font-weight: 600; }
[data-testid="stSidebarContent"] [data-testid="stSelectbox"] * { font-size: .8rem; }
.tables { list-style: none; margin: 0; padding: 0; }
ul.tables, .tables li { text-align: right !important; }
.tables li { margin: 0; padding: .5rem 0; border-top: 1px solid #4a58c4; line-height: 1.35; }
.tables small { display: block; color: #cdd3ff; font-size: .82rem; }

/* Phones: Streamlit opens a chat page scrolled to its end, so the opening screen must fit. */
@media (max-width: 640px) {
  [data-testid="stMainBlockContainer"] { padding-top: 4.25rem; padding-bottom: 1rem; }
  .hero { padding: 1.25rem; margin-bottom: 1.25rem; }
  .hero .title { font-size: 1.7rem; }
  .hero .lead { font-size: 1rem; margin: .5rem 0 .75rem; }
  .hero .facts span { font-size: .85rem; padding: .2rem .65rem; }
  [class*="st-key-example-"] button { min-height: 3.1rem; padding: .4rem .9rem; }
  [data-testid="stHorizontalBlock"]:has([class*="st-key-example-"]) { gap: .6rem; }
  [data-testid="stChatMessage"] { padding: .9rem .75rem; }
}
</style>
"""

HERO_HTML = """
<div class="hero">
  <div class="title" role="heading" aria-level="1">שאלות למערכת ה-ERP</div>
  <div class="lead">שאלו שאלה עסקית בעברית. התשובה מגיעה ממסד הנתונים, עם השאילתה שהורצה.</div>
  <div class="facts"><span>קריאה בלבד</span><span>טבלה וקובץ CSV</span>
  <span>ה-SQL והצעדים גלויים</span></div>
</div>
"""

TOPLINE_HTML = '<div class="topline" role="heading" aria-level="1">שאלות למערכת ה-ERP</div>'


def tables_html(names: list[str]) -> str:
    """Return the sidebar list of tables, with a Hebrew label and the real name of each."""
    rows = (
        f"<li>{html.escape(TABLE_LABELS.get(name, name))}<small>{html.escape(name)}</small></li>"
        for name in names
    )
    return f'<ul class="tables">{"".join(rows)}</ul>'


def safe_markdown(text: str) -> str:
    """Escape model text so that it cannot load images, add links or turn into LaTeX."""
    text = re.sub(r"([\\`*_\[\]<>$#|~:])", r"\\\1", text)
    return text.replace("\n", "  \n")


def to_frame(result: dict) -> pd.DataFrame:
    """Turn a query result into a table, making repeated column names unique."""
    names: list[str] = []
    for column in result["columns"]:
        name, copy = column, 2
        while name in names:
            name, copy = f"{column} ({copy})", copy + 1
        names.append(name)
    return pd.DataFrame(result["rows"], columns=names)


def number_formats(result: dict) -> dict[str, str]:
    """Return a format with thousands separators for every column that holds amounts or counts."""
    frame = to_frame(result)
    formats = {}
    for column in _measures(frame):
        values = frame[column].dropna()
        # Show the same number of decimals in the whole column, and at most 4.
        decimals = max((len(f"{v:.4f}".rstrip("0").partition(".")[2]) for v in values), default=0)
        formats[column] = f"%,.{decimals}f"
    return formats


def add_commas(text: str, results: list[dict]) -> str:
    """Add thousands separators to the amounts and counts in a reply, for display only.

    A whole number can also be a year or an ID, so it changes only if it is a value of an
    amount or count column in the query results.
    """
    amounts: set[float] = set()
    for result in results:
        frame = to_frame(result)
        for column in _measures(frame):
            amounts.update(frame[column].dropna())

    def separate(match: re.Match) -> str:
        number = match.group()
        whole, dot, decimals = number.partition(".")
        if DATE.fullmatch(number) or not whole.isdigit() or whole.startswith("0"):
            return number
        if not dot and (_is_year(int(whole)) or not any(matches(number, v) for v in amounts)):
            return number
        return f"{int(whole):,}{dot}{decimals}"

    return re.sub(f"{DATE.pattern}|{NUMBER.pattern}", separate, text)


def to_csv(result: dict) -> bytes:
    """Return the result as CSV that Excel opens correctly in Hebrew."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([_csv_cell(value) for value in result["columns"]])
    writer.writerows([[_csv_cell(value) for value in row] for row in result["rows"]])
    return buffer.getvalue().encode("utf-8-sig")


def _csv_cell(value: object) -> object:
    """Prefix text that a spreadsheet would run as a formula."""
    if isinstance(value, str) and value[:1] in "=+-@\t\r" and value:
        return "'" + value
    return value


def bar_chart(result: dict) -> alt.Chart | None:
    """Return ranked bars when the result is one name column and one measure, else None."""
    frame = to_frame(result)
    if not 2 <= len(frame) <= 20 or result["truncated"]:
        return None
    text = [c for c in frame if frame[c].map(lambda v: isinstance(v, str)).all()]
    numeric = [c for c in frame if pd.api.types.is_numeric_dtype(frame[c]) and not _is_id(c)]
    if len(text) > 1:  # a name next to its ID, such as a customer and its code
        text = [c for c in text if not _is_id(c)]
    if len(text) != 1 or len(numeric) != 1 or frame[text[0]].duplicated().any():
        return None
    data = pd.DataFrame({"name": frame[text[0]], "value": frame[numeric[0]]})
    if data["value"].isna().any() or (data["value"] < 0).any():
        return None
    return (
        alt.Chart(data)
        .mark_bar(color="#2b3fd1", size=18, cornerRadiusEnd=4)
        .encode(
            x=alt.X("value:Q", title=numeric[0], axis=alt.Axis(tickCount=5, format=",.10~f")),
            y=alt.Y("name:N", title=None, sort=None, axis=alt.Axis(labelLimit=220)),
            tooltip=[
                alt.Tooltip("name:N", title=text[0]),
                alt.Tooltip("value:Q", title=numeric[0], format=",.2~f"),
            ],
        )
        .properties(height=alt.Step(30))
    )


def _measures(frame: pd.DataFrame) -> list[str]:
    """Return the columns that hold amounts or counts, and not IDs or years."""
    return [
        column
        for column in frame
        if pd.api.types.is_numeric_dtype(frame[column])
        and not _ID.search(column)
        and not frame[column].dropna().map(_is_year).all()
    ]


def _is_year(value: float) -> bool:
    return value == int(value) and 1900 <= value <= 2100


_ENTITY = "(לקוח|מוצר|הזמנה|עובד|ספק|קטגוריה|משלח)"
_ID = re.compile(rf"id$|\bid\b|מזהה|\bה?קוד\b|(מספר|מס') ה?{_ENTITY}\b|^ה?{_ENTITY}$", re.I)


def _is_id(column: str) -> bool:
    return bool(_ID.search(column) or re.search("שנה|חודש", column))
