"""Pure helpers for the app: texts, safe rendering, CSV and the optional chart."""

import csv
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
    if len(text) != 1 or len(numeric) != 1 or frame[text[0]].duplicated().any():
        return None
    data = pd.DataFrame({"name": frame[text[0]], "value": frame[numeric[0]]})
    if data["value"].isna().any() or (data["value"] < 0).any():
        return None
    return (
        alt.Chart(data)
        .mark_bar(color="#257de0", size=16, cornerRadiusEnd=4)
        .encode(
            x=alt.X("value:Q", title=numeric[0], axis=alt.Axis(tickCount=5, format=",.10~f")),
            y=alt.Y("name:N", title=None, sort=None, axis=alt.Axis(labelLimit=220)),
            tooltip=[
                alt.Tooltip("name:N", title=text[0]),
                alt.Tooltip("value:Q", title=numeric[0], format=",.2~f"),
            ],
        )
        .properties(height=alt.Step(26))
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
