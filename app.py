
import csv
import io
import sqlite3
from datetime import date, datetime
from functools import wraps

from flask import (
    Flask, render_template, request, redirect,
    url_for, flash, Response, session
)
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = "change-this-to-a-long-random-secret-key"

DATABASE = "expenses.db"

CATEGORIES = [
    "Food", "Travel", "Education", "Shopping",
    "Entertainment", "Bills", "Health", "Other"
]


def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def login_required(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in first.", "error")
            return redirect(url_for("login"))
        return function(*args, **kwargs)
    return wrapper


def init_db():
    conn = get_db()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL
        )
    """)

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

    # Add user_id to an existing expenses table if needed.
    expense_columns = [
        row["name"] for row in
        conn.execute("PRAGMA table_info(expenses)").fetchall()
    ]

    if "user_id" not in expense_columns:
        conn.execute("ALTER TABLE expenses ADD COLUMN user_id INTEGER")

    # Rebuild old budgets table to support separate user budgets.
    budget_exists = conn.execute("""
        SELECT name FROM sqlite_master
        WHERE type='table' AND name='budgets'
    """).fetchone()

    if not budget_exists:
        conn.execute("""
            CREATE TABLE budgets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                month TEXT NOT NULL,
                amount REAL NOT NULL,
                UNIQUE(user_id, month)
            )
        """)
    else:
        budget_columns = [
            row["name"] for row in
            conn.execute("PRAGMA table_info(budgets)").fetchall()
        ]

        if "user_id" not in budget_columns:
            conn.execute("ALTER TABLE budgets RENAME TO old_budgets")

            conn.execute("""
                CREATE TABLE budgets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    month TEXT NOT NULL,
                    amount REAL NOT NULL,
                    UNIQUE(user_id, month)
                )
            """)

            conn.execute("""
                INSERT INTO budgets (month, amount)
                SELECT month, amount FROM old_budgets
            """)

            conn.execute("DROP TABLE old_budgets")

    conn.commit()
    conn.close()


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not username or not email or not password:
            flash("Please fill in all fields.", "error")
            return redirect(url_for("register"))

        if len(password) < 8:
            flash("Password must contain at least 8 characters.", "error")
            return redirect(url_for("register"))

        conn = get_db()

        try:
            existing_users = conn.execute(
                "SELECT COUNT(*) FROM users"
            ).fetchone()[0]

            cursor = conn.execute("""
                INSERT INTO users (username, email, password)
                VALUES (?, ?, ?)
            """, (
                username,
                email,
                generate_password_hash(password)
            ))

            user_id = cursor.lastrowid

            # Give the first registered account any existing project data.
            if existing_users == 0:
                conn.execute(
                    "UPDATE expenses SET user_id=? WHERE user_id IS NULL",
                    (user_id,)
                )
                conn.execute(
                    "UPDATE budgets SET user_id=? WHERE user_id IS NULL",
                    (user_id,)
                )

            conn.commit()

            session.clear()
            session["user_id"] = user_id
            session["username"] = username

            flash("Account created successfully!", "success")
            return redirect(url_for("index"))

        except sqlite3.IntegrityError:
            conn.rollback()
            flash("This email is already registered.", "error")

        finally:
            conn.close()

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE email=?", (email,)
        ).fetchone()
        conn.close()

        if user and check_password_hash(user["password"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]

            flash("Welcome back!", "success")
            return redirect(url_for("index"))

        flash("Invalid email or password.", "error")

    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))


@app.route("/")
@login_required
def index():
    conn = get_db()
    user_id = session["user_id"]

    month = request.args.get("month", date.today().strftime("%Y-%m"))
    search = request.args.get("search", "").strip()
    category = request.args.get("category", "")

    query = """
        SELECT * FROM expenses
        WHERE user_id = ?
        AND strftime('%Y-%m', expense_date) = ?
    """
    params = [user_id, month]

    if search:
        query += " AND title LIKE ?"
        params.append(f"%{search}%")

    if category:
        query += " AND category = ?"
        params.append(category)

    query += " ORDER BY expense_date DESC, id DESC"

    expenses = conn.execute(query, params).fetchall()

    total = conn.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM expenses
        WHERE user_id = ?
        AND strftime('%Y-%m', expense_date) = ?
    """, (user_id, month)).fetchone()[0]

    budget_row = conn.execute("""
        SELECT amount FROM budgets
        WHERE user_id=? AND month=?
    """, (user_id, month)).fetchone()

    budget = budget_row["amount"] if budget_row else 0

    category_data = conn.execute("""
        SELECT category, SUM(amount) AS total
        FROM expenses
        WHERE user_id=?
        AND strftime('%Y-%m', expense_date)=?
        GROUP BY category
        ORDER BY total DESC
    """, (user_id, month)).fetchall()

    monthly_data = conn.execute("""
        SELECT strftime('%Y-%m', expense_date) AS month,
               SUM(amount) AS total
        FROM expenses
        WHERE user_id=?
        GROUP BY month
        ORDER BY month DESC
        LIMIT 6
    """, (user_id,)).fetchall()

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
@login_required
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
        INSERT INTO expenses
        (user_id, title, amount, category, expense_date, notes)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (
        session["user_id"], title, amount,
        category, expense_date, notes
    ))
    conn.commit()
    conn.close()

    flash("Expense added successfully!", "success")
    return redirect(url_for("index"))


@app.route("/edit/<int:expense_id>", methods=["POST"])
@login_required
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
        WHERE id=? AND user_id=?
    """, (
        title, amount, category, expense_date,
        notes, expense_id, session["user_id"]
    ))
    conn.commit()
    conn.close()

    flash("Expense updated successfully!", "success")
    return redirect(url_for("index"))


@app.route("/delete/<int:expense_id>", methods=["POST"])
@login_required
def delete_expense(expense_id):
    conn = get_db()
    conn.execute(
        "DELETE FROM expenses WHERE id=? AND user_id=?",
        (expense_id, session["user_id"])
    )
    conn.commit()
    conn.close()

    flash("Expense deleted.", "success")
    return redirect(url_for("index"))


@app.route("/budget", methods=["POST"])
@login_required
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
        INSERT INTO budgets (user_id, month, amount)
        VALUES (?, ?, ?)
        ON CONFLICT(user_id, month)
        DO UPDATE SET amount=excluded.amount
    """, (session["user_id"], month, amount))

    conn.commit()
    conn.close()

    flash("Monthly budget saved!", "success")
    return redirect(url_for("index", month=month))


@app.route("/export")
@login_required
def export_csv():
    conn = get_db()
    rows = conn.execute("""
        SELECT title, amount, category, expense_date, notes
        FROM expenses
        WHERE user_id=?
        ORDER BY expense_date DESC
    """, (session["user_id"],)).fetchall()
    conn.close()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Title", "Amount", "Category", "Date", "Notes"])

    for row in rows:
        writer.writerow(list(row))

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={
            "Content-Disposition":
            "attachment; filename=expenses.csv"
        }
    )


init_db()

if __name__ == "__main__":
    app.run(debug=True)
