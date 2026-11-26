import os
import sqlite3
from datetime import date
from functools import wraps

from flask import (Flask, render_template, request, redirect,
                   url_for, session, flash, g)
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = "change-this-secret-key"
DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "jobs.db")

CATEGORIES = ["Food & Beverage", "Retail", "Tutoring", "Delivery",
              "Office / Data Entry", "Event Staff", "Online / Freelance", "Other"]


# ---------- database ----------
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db:
        db.close()


def init_db():
    db = sqlite3.connect(DB)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS users(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL, college TEXT, area TEXT,
        role TEXT DEFAULT 'student');
    CREATE TABLE IF NOT EXISTS jobs(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL, company TEXT NOT NULL, category TEXT,
        location TEXT NOT NULL, salary TEXT, hours TEXT,
        description TEXT, posted TEXT);
    CREATE TABLE IF NOT EXISTS applications(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id INTEGER, user_id INTEGER, applied_on TEXT,
        UNIQUE(job_id, user_id));
    """)
    if not db.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
        db.execute("INSERT INTO users(name,email,password,role) VALUES(?,?,?,?)",
                   ("Admin", "admin@jobfinder.com",
                    generate_password_hash("admin123"), "admin"))
    if not db.execute("SELECT 1 FROM jobs").fetchone():
        t = str(date.today())
        sample = [
            ("Cafe Counter Staff", "Brew & Bite", "Food & Beverage", "Tiruppur",
             "Rs. 300 / day", "4 PM - 8 PM", "Take orders, serve customers and keep the counter clean.", t),
            ("Maths Tutor (Class 8-10)", "Bright Minds Academy", "Tutoring", "Avinashi",
             "Rs. 5,000 / month", "6 PM - 8 PM", "Teach school students maths. Good communication needed.", t),
            ("Shop Assistant", "Fashion Hub", "Retail", "Tiruppur",
             "Rs. 350 / day", "10 AM - 2 PM (weekends)", "Help customers, arrange stock and billing support.", t),
            ("Food Delivery Partner", "QuickEats", "Delivery", "Coimbatore",
             "Rs. 400 / day", "Flexible", "Own bike and licence required. Deliver orders nearby.", t),
            ("Data Entry Operator", "Sri Traders", "Office / Data Entry", "Palladam",
             "Rs. 6,000 / month", "5 PM - 8 PM", "Enter bills and stock details into Excel.", t),
            ("Event Volunteer Staff", "Star Events", "Event Staff", "Tiruppur",
             "Rs. 500 / event", "Weekends", "Help with setup, guest welcome and coordination.", t),
        ]
        db.executemany("INSERT INTO jobs(title,company,category,location,salary,hours,description,posted) "
                       "VALUES(?,?,?,?,?,?,?,?)", sample)
    db.commit()
    db.close()


# ---------- helpers ----------
def login_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if "user_id" not in session:
            flash("Please login first.", "error")
            return redirect(url_for("login"))
        return f(*a, **kw)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if session.get("role") != "admin":
            flash("Admin access only.", "error")
            return redirect(url_for("login"))
        return f(*a, **kw)
    return wrapper


# ---------- auth ----------
@app.route("/")
def index():
    db = get_db()
    jobs = db.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT 3").fetchall()
    total = db.execute("SELECT COUNT(*) c FROM jobs").fetchone()["c"]
    return render_template("index.html", jobs=jobs, total=total)


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        f = request.form
        try:
            get_db().execute(
                "INSERT INTO users(name,email,password,college,area) VALUES(?,?,?,?,?)",
                (f["name"].strip(), f["email"].strip().lower(),
                 generate_password_hash(f["password"]),
                 f["college"].strip(), f["area"].strip()))
            get_db().commit()
            flash("Registration successful. Please login.", "success")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("Email already registered.", "error")
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = get_db().execute("SELECT * FROM users WHERE email=?",
                                (request.form["email"].strip().lower(),)).fetchone()
        if user and check_password_hash(user["password"], request.form["password"]):
            session.update(user_id=user["id"], name=user["name"],
                           role=user["role"], area=user["area"] or "")
            return redirect(url_for("admin" if user["role"] == "admin" else "jobs"))
        flash("Invalid email or password.", "error")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


# ---------- jobs ----------
@app.route("/jobs")
def jobs():
    db = get_db()
    q = request.args.get("q", "").strip()
    location = request.args.get("location", "")
    category = request.args.get("category", "")
    sql, params = "SELECT * FROM jobs WHERE 1=1", []
    if q:
        sql += " AND (title LIKE ? OR company LIKE ? OR description LIKE ?)"
        params += [f"%{q}%"] * 3
    if location:
        sql += " AND location = ?"
        params.append(location)
    if category:
        sql += " AND category = ?"
        params.append(category)
    # "Nearby": jobs in the student's own area come first
    area = session.get("area", "")
    sql += " ORDER BY (LOWER(location)=LOWER(?)) DESC, id DESC"
    params.append(area)
    results = db.execute(sql, params).fetchall()
    locations = [r["location"] for r in db.execute(
        "SELECT DISTINCT location FROM jobs ORDER BY location")]
    return render_template("jobs.html", jobs=results, locations=locations,
                           categories=CATEGORIES, q=q, sel_loc=location,
                           sel_cat=category, area=area)


@app.route("/job/<int:job_id>")
def job_detail(job_id):
    db = get_db()
    job = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not job:
        flash("Job not found.", "error")
        return redirect(url_for("jobs"))
    applied = False
    if "user_id" in session:
        applied = db.execute("SELECT 1 FROM applications WHERE job_id=? AND user_id=?",
                             (job_id, session["user_id"])).fetchone() is not None
    return render_template("job_detail.html", job=job, applied=applied)


@app.route("/apply/<int:job_id>", methods=["POST"])
@login_required
def apply(job_id):
    if session.get("role") == "admin":
        flash("Admin cannot apply for jobs.", "error")
        return redirect(url_for("job_detail", job_id=job_id))
    try:
        get_db().execute("INSERT INTO applications(job_id,user_id,applied_on) VALUES(?,?,?)",
                         (job_id, session["user_id"], str(date.today())))
        get_db().commit()
        flash("Applied successfully!", "success")
    except sqlite3.IntegrityError:
        flash("You already applied for this job.", "error")
    return redirect(url_for("job_detail", job_id=job_id))


@app.route("/my-applications")
@login_required
def my_applications():
    rows = get_db().execute(
        "SELECT j.*, a.applied_on FROM applications a JOIN jobs j ON j.id=a.job_id "
        "WHERE a.user_id=? ORDER BY a.id DESC", (session["user_id"],)).fetchall()
    return render_template("my_applications.html", rows=rows)


# ---------- admin ----------
@app.route("/admin", methods=["GET", "POST"])
@admin_required
def admin():
    db = get_db()
    if request.method == "POST":
        f = request.form
        db.execute("INSERT INTO jobs(title,company,category,location,salary,hours,description,posted) "
                   "VALUES(?,?,?,?,?,?,?,?)",
                   (f["title"], f["company"], f["category"], f["location"].strip().title(),
                    f["salary"], f["hours"], f["description"], str(date.today())))
        db.commit()
        flash("Job added successfully.", "success")
        return redirect(url_for("admin"))
    jobs = db.execute("SELECT * FROM jobs ORDER BY id DESC").fetchall()
    apps = db.execute(
        "SELECT u.name, u.email, u.college, j.title, a.applied_on FROM applications a "
        "JOIN users u ON u.id=a.user_id JOIN jobs j ON j.id=a.job_id ORDER BY a.id DESC").fetchall()
    return render_template("admin.html", jobs=jobs, apps=apps, categories=CATEGORIES)


@app.route("/admin/delete/<int:job_id>", methods=["POST"])
@admin_required
def delete_job(job_id):
    db = get_db()
    db.execute("DELETE FROM jobs WHERE id=?", (job_id,))
    db.execute("DELETE FROM applications WHERE job_id=?", (job_id,))
    db.commit()
    flash("Job deleted.", "success")
    return redirect(url_for("admin"))


if __name__ == "__main__":
    init_db()
    app.run(debug=True)
