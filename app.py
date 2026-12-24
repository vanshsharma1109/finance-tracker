"""A small personal finance tracker: transactions, budgets and reports."""
import csv
import io
import os
import secrets
import sqlite3
from datetime import date
from decimal import Decimal, InvalidOperation

from flask import Flask, Response, abort, flash, g, redirect, render_template, request, session, url_for

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(16)
app.config["DATABASE"] = os.path.join(app.root_path, "finance.db")
CURRENCY = os.environ.get("CURRENCY", "₹")

CATEGORIES = {
    "expense": ["Food", "Rent", "Transport", "Bills", "Shopping", "Health", "Fun", "Other"],
    "income": ["Salary", "Freelance", "Gift", "Other"],
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('income', 'expense')),
    category TEXT NOT NULL,
    amount INTEGER NOT NULL CHECK (amount > 0),
    note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS budgets (
    month TEXT NOT NULL,
    category TEXT NOT NULL,
    amount INTEGER NOT NULL CHECK (amount > 0),
    PRIMARY KEY (month, category)
);
"""


# ---------- database ----------
def db():
    """One connection per request."""
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.executescript(SCHEMA)
    return g.db


@app.teardown_appcontext
def close_db(_error):
    conn = g.pop("db", None)
    if conn:
        conn.close()


# ---------- helpers ----------
# Money is stored as whole paise/cents, because floats lose precision.
def to_minor(text):
    try:
        value = Decimal(text.strip())
    except InvalidOperation:
        raise ValueError("Enter the amount as a number.")
    if not value.is_finite() or not Decimal("0.01") <= value <= 10**10:
        raise ValueError("Amount must be between 0.01 and 10 billion.")
    return int(round(value * 100))


@app.template_filter("money")
def money(minor):
    sign = "-" if minor < 0 else ""
    return f"{sign}{CURRENCY}{abs(minor) / 100:,.2f}"


def chosen_month():
    """The ?month=YYYY-MM in the URL, or this month if missing or invalid."""
    month = request.args.get("month", "")
    try:
        date.fromisoformat(month + "-01")
    except ValueError:
        return date.today().strftime("%Y-%m")
    return month


def month_rows(month):
    return db().execute(
        "SELECT * FROM transactions WHERE substr(day, 1, 7) = ? ORDER BY day DESC, id DESC",
        (month,),
    ).fetchall()


def totals(rows):
    income = sum(r["amount"] for r in rows if r["kind"] == "income")
    expense = sum(r["amount"] for r in rows if r["kind"] == "expense")
    return {"income": income, "expense": expense, "net": income - expense}


def spent_by_category(rows):
    spent = {}
    for r in rows:
        if r["kind"] == "expense":
            spent[r["category"]] = spent.get(r["category"], 0) + r["amount"]
    return dict(sorted(spent.items(), key=lambda item: item[1], reverse=True))


# Every form carries a secret token, so other websites can't submit it for you.
@app.before_request
def check_csrf():
    session.setdefault("csrf", secrets.token_hex(16))
    if request.method == "POST" and request.form.get("csrf") != session["csrf"]:
        abort(400)


@app.context_processor
def shared_values():
    return {"categories": CATEGORIES, "today": date.today().isoformat()}


# ---------- pages ----------
@app.route("/")
def dashboard():
    month = chosen_month()
    rows = month_rows(month)
    return render_template("dashboard.html", month=month, rows=rows, totals=totals(rows))


def read_form(form):
    """Check a submitted transaction and return its database values."""
    day = date.fromisoformat(form["day"]).isoformat()
    kind, category = form["kind"], form["category"]
    if category not in CATEGORIES.get(kind, []):
        raise ValueError("That category doesn't match income or expense.")
    return day, kind, category, to_minor(form["amount"]), form.get("note", "").strip()[:100]


@app.post("/add")
def add():
    month = None
    try:
        values = read_form(request.form)
        with db() as conn:
            conn.execute(
                "INSERT INTO transactions (day, kind, category, amount, note) VALUES (?, ?, ?, ?, ?)",
                values,
            )
        month = values[0][:7]
        flash("Transaction added.")
    except ValueError as error:
        flash(str(error))
    return redirect(url_for("dashboard", month=month))


@app.route("/edit/<int:row_id>", methods=["GET", "POST"])
def edit(row_id):
    row = db().execute("SELECT * FROM transactions WHERE id = ?", (row_id,)).fetchone()
    if row is None:
        abort(404)
    if request.method == "POST":
        try:
            values = read_form(request.form)
            with db() as conn:
                conn.execute(
                    "UPDATE transactions SET day = ?, kind = ?, category = ?, amount = ?, note = ? WHERE id = ?",
                    (*values, row_id),
                )
            flash("Changes saved.")
            return redirect(url_for("dashboard", month=values[0][:7]))
        except ValueError as error:
            flash(str(error))
    return render_template("edit.html", row=row, month=row["day"][:7])


@app.post("/delete/<int:row_id>")
def delete(row_id):
    with db() as conn:
        conn.execute("DELETE FROM transactions WHERE id = ?", (row_id,))
    flash("Transaction deleted.")
    return redirect(url_for("dashboard", month=request.form.get("month")))


@app.route("/budgets", methods=["GET", "POST"])
def budgets():
    month = chosen_month()
    if request.method == "POST":
        try:
            category = request.form["category"]
            if category not in CATEGORIES["expense"]:
                raise ValueError("Pick an expense category.")
            amount = to_minor(request.form["amount"])
            with db() as conn:
                conn.execute("INSERT OR REPLACE INTO budgets VALUES (?, ?, ?)", (month, category, amount))
            flash("Budget saved.")
        except ValueError as error:
            flash(str(error))
        return redirect(url_for("budgets", month=month))

    spent = spent_by_category(month_rows(month))
    items = db().execute("SELECT * FROM budgets WHERE month = ? ORDER BY category", (month,)).fetchall()
    return render_template("budgets.html", month=month, items=items, spent=spent)


@app.route("/reports")
def reports():
    month = chosen_month()
    rows = month_rows(month)
    # Last six months that have data, up to the chosen one.
    trend = db().execute(
        """SELECT substr(day, 1, 7) AS month,
                  SUM(CASE WHEN kind = 'income' THEN amount ELSE 0 END) AS income,
                  SUM(CASE WHEN kind = 'expense' THEN amount ELSE 0 END) AS expense
           FROM transactions WHERE substr(day, 1, 7) <= ?
           GROUP BY 1 ORDER BY 1 DESC LIMIT 6""",
        (month,),
    ).fetchall()
    return render_template("reports.html", month=month, totals=totals(rows),
                           spent=spent_by_category(rows), trend=trend)


@app.route("/export")
def export():
    month = chosen_month()
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["date", "type", "category", "amount", "note"])
    for r in month_rows(month):
        note = r["note"]
        if note.startswith(("=", "+", "-", "@")):
            note = "'" + note  # stop spreadsheets running it as a formula
        writer.writerow([r["day"], r["kind"], r["category"], f"{r['amount'] / 100:.2f}", note])
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=finance-{month}.csv"})


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
