
import csv
import io
import sqlite3
from datetime import date, datetime
from flask import Flask, render_template, request, redirect, url_for, flash, Response

app = Flask(__name__)
app.secret_key = "student-expense-tracker-secret"
DATABASE = "expenses.db"

CATEGORIES = [
    "Food", "Travel", "Education", "Shopping",
    "Entertainment", "Bills", "Health", "Other"
]


def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS expenses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            amount REAL NOT NULL,
            category TEXT NOT NULL,
            expense_date TEXT NOT NULL,
            notes TEXT DEFAULT ''
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS budgets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            month TEXT UNIQUE NOT NULL,
            amount REAL NOT NULL
        )
    """)
    conn.commit()
    conn.close()


@app.route("/")
def index():
    conn = get_db()

    month = request.args.get("month", date.today().strftime("%Y-%m"))
    search = request.args.get("search", "").strip()
    category = request.args.get("category", "")

    query = "SELECT * FROM expenses WHERE strftime('%Y-%m', expense_date) = ?"
    params = [month]

    if search:
        query += " AND title LIKE ?"
        params.append(f"%{search}%")

    if category:
        query += " AND category = ?"
        params.append(category)

    query += " ORDER BY expense_date DESC, id DESC"

    expenses = conn.execute(query, params).fetchall()

    total = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM expenses WHERE strftime('%Y-%m', expense_date) = ?",
        (month,)
    ).fetchone()[0]

    budget_row = conn.execute(
        "SELECT amount FROM budgets WHERE month = ?", (month,)
    ).fetchone()

    budget = budget_row["amount"] if budget_row else 0

    category_data = conn.execute("""
        SELECT category, SUM(amount) AS total
        FROM expenses
        WHERE strftime('%Y-%m', expense_date) = ?
        GROUP BY category
        ORDER BY total DESC
    """, (month,)).fetchall()

    monthly_data = conn.execute("""
        SELECT strftime('%Y-%m', expense_date) AS month,
               SUM(amount) AS total
        FROM expenses
        GROUP BY month
        ORDER BY month DESC
        LIMIT 6
    """).fetchall()

    conn.close()

    return render_template(
        "index.html",
        expenses=expenses,
        total=total,
        budget=budget,
        remaining=budget-total,
        categories=CATEGORIES,
        category_data=category_data,
        monthly_data=list(reversed(monthly_data)),
        month=month,
        search=search,
        selected_category=category
    )


@app.route("/add", methods=["POST"])
def add_expense():
    title = request.form.get("title", "").strip()
    category = request.form.get("category", "")
    expense_date = request.form.get("expense_date", "")
    notes = request.form.get("notes", "").strip()

    try:
        amount = float(request.form.get("amount", ""))
        if amount <= 0:
            raise ValueError
        datetime.strptime(expense_date, "%Y-%m-%d")
    except ValueError:
        flash("Enter a valid positive amount and date.", "error")
        return redirect(url_for("index"))

    if not title or category not in CATEGORIES:
        flash("Please enter a title and valid category.", "error")
        return redirect(url_for("index"))

    conn = get_db()
    conn.execute("""
        INSERT INTO expenses (title, amount, category, expense_date, notes)
        VALUES (?, ?, ?, ?, ?)
    """, (title, amount, category, expense_date, notes))
    conn.commit()
    conn.close()

    flash("Expense added successfully!", "success")
    return redirect(url_for("index"))


@app.route("/edit/<int:expense_id>", methods=["POST"])
def edit_expense(expense_id):
    title = request.form.get("title", "").strip()
    category = request.form.get("category", "")
    expense_date = request.form.get("expense_date", "")
    notes = request.form.get("notes", "").strip()

    try:
        amount = float(request.form.get("amount", ""))
        if amount <= 0:
            raise ValueError
        datetime.strptime(expense_date, "%Y-%m-%d")
    except ValueError:
        flash("Enter a valid positive amount and date.", "error")
        return redirect(url_for("index"))

    if not title or category not in CATEGORIES:
        flash("Please enter a title and valid category.", "error")
        return redirect(url_for("index"))

    conn = get_db()
    conn.execute("""
        UPDATE expenses
        SET title=?, amount=?, category=?, expense_date=?, notes=?
        WHERE id=?
    """, (title, amount, category, expense_date, notes, expense_id))
    conn.commit()
    conn.close()

    flash("Expense updated successfully!", "success")
    return redirect(url_for("index"))


@app.route("/delete/<int:expense_id>", methods=["POST"])
def delete_expense(expense_id):
    conn = get_db()
    conn.execute("DELETE FROM expenses WHERE id=?", (expense_id,))
    conn.commit()
    conn.close()

    flash("Expense deleted.", "success")
    return redirect(url_for("index"))


@app.route("/budget", methods=["POST"])
def set_budget():
    month = request.form.get("month", "")
    try:
        amount = float(request.form.get("budget", ""))
        datetime.strptime(month, "%Y-%m")
        if amount < 0:
            raise ValueError
    except ValueError:
        flash("Enter a valid budget and month.", "error")
        return redirect(url_for("index"))

    conn = get_db()
    conn.execute("""
        INSERT INTO budgets (month, amount)
        VALUES (?, ?)
        ON CONFLICT(month) DO UPDATE SET amount=excluded.amount
    """, (month, amount))
    conn.commit()
    conn.close()

    flash("Monthly budget saved!", "success")
    return redirect(url_for("index", month=month))


@app.route("/export")
def export_csv():
    conn = get_db()
    rows = conn.execute("""
        SELECT title, amount, category, expense_date, notes
        FROM expenses ORDER BY expense_date DESC
    """).fetchall()
    conn.close()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Title", "Amount", "Category", "Date", "Notes"])

    for row in rows:
        writer.writerow(list(row))

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=expenses.csv"}
    )


init_db()

if __name__ == "__main__":
    app.run(debug=True)
