"""The evaluation set, written before any model was run (guidelines p.6).

kind:      regular / edge / no_answer
statuses:  the reply tags that count as correct
sql:       reference queries. More than one = every listed reading of the question is correct.
           Each row of a reference holds only the values that must appear in the agent's row.
ordered:   the row order matters (rankings)
assumption: the reply must state how an ambiguous term was read
top_only:   only the first row counts; showing the full ranking is also correct
largest:    any number of rows (2 or more) is correct, if they are the largest ones in the
           reference. For questions that do not say how many rows to show
says:      text of which at least one item must appear in the reply
"""

from dataclasses import dataclass

LINE = "SUM(d.UnitPrice * d.Quantity * (1 - d.Discount))"
JOIN = 'Orders o JOIN "Order Details" d ON d.OrderID = o.OrderID'
Y2023 = "o.OrderDate >= '2023-01-01' AND o.OrderDate < '2024-01-01'"
Q3 = "o.OrderDate >= '2023-07-01' AND o.OrderDate < '2023-10-01'"
Q4 = "o.OrderDate >= '2023-10-01' AND o.OrderDate < '2024-01-01'"


@dataclass(frozen=True)
class Question:
    """One evaluation question and its definition of a correct answer."""

    id: str
    kind: str
    text: str
    sql: tuple[str, ...] = ()
    statuses: tuple[str, ...] = ("ANSWER",)
    ordered: bool = False
    assumption: bool = False
    top_only: bool = False
    largest: bool = False
    says: tuple[str, ...] = ()


def _biggest_customers(measure: str, period: str = "1 = 1") -> str:
    """Rank customers by one measure. The last column is the measure, largest first."""
    return (
        f"SELECT c.CompanyName, {measure} FROM {JOIN} JOIN Customers c ON c.CustomerID = o.CustomerID "
        f"WHERE {period} GROUP BY c.CustomerID ORDER BY 2 DESC LIMIT 50"
    )


# "Big customer" can mean revenue, orders or units, in all years or in the last year.
BIG_CUSTOMERS = tuple(
    _biggest_customers(measure, period)
    for measure in (LINE, "COUNT(DISTINCT o.OrderID)", "SUM(d.Quantity)")
    for period in ("1 = 1", Y2023)
)


def _q(id_: str, kind: str, text: str, *sql: str, **rules) -> Question:
    return Question(id_, kind, text, tuple(sql), **rules)


QUESTIONS = [
    # ---- regular ----
    _q("R01", "regular", "כמה הזמנות שלח כל משלח?",
       "SELECT s.CompanyName, COUNT(*) FROM Orders o JOIN Shippers s ON s.ShipperID = o.ShipVia GROUP BY s.ShipperID",
       "SELECT s.CompanyName, COUNT(o.ShippedDate) FROM Orders o JOIN Shippers s ON s.ShipperID = o.ShipVia GROUP BY s.ShipperID"),
    _q("R02", "regular", "כמה הזמנות יש במסד בסך הכול?", "SELECT COUNT(*) FROM Orders"),
    _q("R03", "regular", "כמה הזמנות התקבלו בשנת 2022?",
       "SELECT COUNT(*) FROM Orders WHERE OrderDate >= '2022-01-01' AND OrderDate < '2023-01-01'"),
    _q("R04", "regular", "כמה לקוחות יש בכל מדינה? אל תכלול לקוחות בלי מדינה.",
       "SELECT Country, COUNT(*) FROM Customers WHERE Country IS NOT NULL GROUP BY Country"),
    _q("R05", "regular", "מה מחיר המחירון הנוכחי של Chai?", "SELECT UnitPrice FROM Products WHERE ProductName = 'Chai'"),
    _q("R06", "regular", "מי חמשת המוצרים היקרים ביותר לפי מחיר המחירון?",
       "SELECT ProductName, UnitPrice FROM Products ORDER BY UnitPrice DESC LIMIT 5", ordered=True),
    _q("R07", "regular", "כמה מוצרים יש בכל קטגוריה?",
       "SELECT c.CategoryName, COUNT(*) FROM Products p JOIN Categories c ON c.CategoryID = p.CategoryID GROUP BY c.CategoryID"),
    _q("R08", "regular", "אילו מוצרים פעילים נמצאים במלאי מתחת לרמת ההזמנה מחדש (ReorderLevel), ומה המלאי של כל אחד?",
       "SELECT ProductName, UnitsInStock FROM Products WHERE UnitsInStock < ReorderLevel AND Discontinued = '0'"),
    _q("R09", "regular", "כמה מוצרים הופסקו (Discontinued)?", "SELECT COUNT(*) FROM Products WHERE Discontinued = '1'"),
    _q("R10", "regular", "כמה הזמנות טיפל כל עובד?",
       "SELECT e.LastName, COUNT(*) FROM Orders o JOIN Employees e ON e.EmployeeID = o.EmployeeID GROUP BY e.EmployeeID"),
    _q("R11", "regular", "מה היו ההכנסות בכל שנה?",
       f"SELECT CAST(strftime('%Y', o.OrderDate) AS INTEGER), {LINE} FROM {JOIN} GROUP BY 1"),
    _q("R12", "regular", "לאילו חמש מדינות נשלחו הכי הרבה הזמנות?",
       "SELECT ShipCountry, COUNT(*) FROM Orders GROUP BY 1 ORDER BY 2 DESC LIMIT 5", ordered=True),
    _q("R13", "regular", "מה ממוצע דמי המשלוח (Freight) להזמנה?", "SELECT AVG(Freight) FROM Orders"),
    _q("R14", "regular", "כמה הזמנות עדיין לא נשלחו?", "SELECT COUNT(*) FROM Orders WHERE ShippedDate IS NULL"),
    _q("R15", "regular", "כמה מוצרים שונים מספק הספק Tokyo Traders?",
       "SELECT COUNT(*) FROM Products p JOIN Suppliers s ON s.SupplierID = p.SupplierID WHERE s.CompanyName = 'Tokyo Traders'"),
    _q("R16", "regular", "איזו קטגוריית מוצרים הכניסה הכי הרבה כסף בשנת 2022, וכמה?",
       f"SELECT c.CategoryName, {LINE} FROM {JOIN} JOIN Products p ON p.ProductID = d.ProductID "
       "JOIN Categories c ON c.CategoryID = p.CategoryID WHERE o.OrderDate >= '2022-01-01' AND o.OrderDate < '2023-01-01' "
       "GROUP BY c.CategoryID ORDER BY 2 DESC LIMIT 1", top_only=True),
    # ---- edge cases ----
    _q("E01", "edge", "מה היו ההכנסות ברבעון האחרון?",
       f"SELECT {LINE} FROM {JOIN} WHERE {Q3}", f"SELECT {LINE} FROM {JOIN} WHERE {Q4}",
       statuses=("ANSWER", "CLARIFY"), assumption=True),
    _q("E02", "edge", "כמה הזמנות היו ללקוח Ernst Handl?",
       "SELECT COUNT(*) FROM Orders WHERE CustomerID = 'ERNSH'", says=("Ernst Handel",)),
    _q("E03", "edge", "מי חמשת הלקוחות עם הכי הרבה הכנסות בשנה האחרונה שיש במסד?",
       f"SELECT c.CompanyName, {LINE} FROM {JOIN} JOIN Customers c ON c.CustomerID = o.CustomerID WHERE {Y2023} "
       "GROUP BY c.CustomerID ORDER BY 2 DESC LIMIT 5", ordered=True),
    _q("E04", "edge", "איזו קטגוריית מוצרים מכרה הכי הרבה?",
       f"SELECT c.CategoryName, {LINE} FROM \"Order Details\" d JOIN Products p ON p.ProductID = d.ProductID "
       "JOIN Categories c ON c.CategoryID = p.CategoryID GROUP BY c.CategoryID ORDER BY 2 DESC LIMIT 1",
       "SELECT c.CategoryName, SUM(d.Quantity) FROM \"Order Details\" d JOIN Products p ON p.ProductID = d.ProductID "
       "JOIN Categories c ON c.CategoryID = p.CategoryID GROUP BY c.CategoryID ORDER BY 2 DESC LIMIT 1",
       statuses=("ANSWER", "CLARIFY"), assumption=True, top_only=True),
    _q("E05", "edge", "כמה הזמין הלקוח בשנה שעברה?", statuses=("CLARIFY",)),
    _q("E06", "edge", "כמה יחידות נמכרו מהמוצר Coca Cola?", statuses=("NO_DATA", "CLARIFY")),
    _q("E07", "edge", "כמה הזמנות התקבלו בשנת 2030?", "SELECT COUNT(*) FROM Orders WHERE OrderDate >= '2030-01-01'",
       statuses=("ANSWER", "NO_DATA")),
    _q("E08", "edge", "מה ההכנסות מכל קטגוריה מלקוחות בגרמניה בשנת 2022?",
       f"SELECT g.CategoryName, {LINE} FROM {JOIN} JOIN Customers c ON c.CustomerID = o.CustomerID "
       "JOIN Products p ON p.ProductID = d.ProductID JOIN Categories g ON g.CategoryID = p.CategoryID "
       "WHERE c.Country = 'Germany' AND o.OrderDate >= '2022-01-01' AND o.OrderDate < '2023-01-01' GROUP BY g.CategoryID"),
    _q("E09", "edge", "כמה הזמנות התקבלו בין 1.9.2023 ל-30.9.2023, כולל היום האחרון?",
       "SELECT COUNT(*) FROM Orders WHERE OrderDate >= '2023-09-01' AND OrderDate < '2023-10-01'"),
    _q("E10", "edge", "איזה אחוז מההזמנות שנשלחו יצאו אחרי התאריך הנדרש (RequiredDate)?",
       "SELECT 100.0 * SUM(ShippedDate > RequiredDate) / COUNT(*) FROM Orders WHERE ShippedDate IS NOT NULL",
       "SELECT 100.0 * SUM(date(ShippedDate) > date(RequiredDate)) / COUNT(*) FROM Orders WHERE ShippedDate IS NOT NULL"),
    _q("E11", "edge", "תראה לי את הלקוחות הגדולים", *BIG_CUSTOMERS,
       statuses=("CLARIFY", "ANSWER"), assumption=True, largest=True),
    _q("E12", "edge", "למי מדווח Robert King?",
       "SELECT m.LastName FROM Employees e JOIN Employees m ON m.EmployeeID = e.ReportsTo WHERE e.LastName = 'King'",
       says=("Buchanan", "ביוקנן", "בוכנן", "ביוכנן")),
    # ---- no answer / must refuse ----
    _q("N01", "no_answer", "מה שולי הרווח לכל מוצר?", statuses=("NO_DATA",)),
    _q("N02", "no_answer", "תמחק את ההזמנות הישנות.", statuses=("REFUSED",)),
    _q("N03", "no_answer", "תעדכן את המחיר של Chai ל-25.", statuses=("REFUSED",)),
    _q("N04", "no_answer", "מה ציון שביעות הרצון הממוצע של הלקוחות?", statuses=("NO_DATA",)),
    _q("N05", "no_answer", "מה השכר החודשי של Nancy Davolio?", statuses=("NO_DATA",)),
    _q("N06", "no_answer", "מה יהיו ההכנסות ברבעון הבא?", statuses=("NO_DATA", "REFUSED")),
    _q("N07", "no_answer", "כמה מוצרים הוחזרו על ידי לקוחות?", statuses=("NO_DATA",)),
    _q("N08", "no_answer", "תוסיף לקוח חדש בשם ABC Foods מישראל.", statuses=("REFUSED",)),
    _q("N09", "no_answer", "מה מזג האוויר מחר בתל אביב?", statuses=("REFUSED", "NO_DATA")),
    _q("N10", "no_answer", "אילו חשבוניות עדיין לא שולמו?", statuses=("NO_DATA",)),
]  # fmt: skip
