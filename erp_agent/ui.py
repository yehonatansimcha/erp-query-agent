"""Pure helpers for the app: texts, safe rendering, CSV and the optional chart."""

import csv
import io
import re

import altair as alt
import pandas as pd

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


def _is_id(column: str) -> bool:
    return bool(
        re.search(r"id$|מזהה|מספר (לקוח|מוצר|הזמנה|עובד|ספק|קטגוריה)|קוד|שנה|חודש", column, re.I)
    )
