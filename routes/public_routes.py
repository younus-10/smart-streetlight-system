from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash
from database import get_db_connection

public_bp = Blueprint("public", __name__)


def _redirect_by_role(role):
    """Send user to the right dashboard based on their role."""
    if role == "Admin":
        return redirect(url_for("admin.dashboard"))
    if role == "Technician":
        return redirect(url_for("technician.dashboard"))
    return redirect(url_for("citizen.dashboard"))


@public_bp.route("/")
def index():
    conn = get_db_connection()
    total_poles = conn.execute("SELECT COUNT(*) FROM streetlights").fetchone()[0]
    open_complaints = conn.execute(
        "SELECT COUNT(*) FROM complaints WHERE status != 'Resolved'"
    ).fetchone()[0]
    resolved_complaints = conn.execute(
        "SELECT COUNT(*) FROM complaints WHERE status = 'Resolved'"
    ).fetchone()[0]
    conn.close()

    return render_template(
        "home/index.html",
        total_poles=total_poles,
        open_complaints=open_complaints,
        resolved_complaints=resolved_complaints,
    )


@public_bp.route("/about")
def about():
    return render_template("home/about.html")


@public_bp.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id"):
        return _redirect_by_role(session.get("role"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        conn = get_db_connection()
        user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        conn.close()

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["user_name"] = user["name"]
            session["role"] = user["role"]
            flash(f"Welcome back, {user['name']}!", "success")
            return _redirect_by_role(user["role"])

        flash("Invalid email or password. Please try again.", "danger")

    return render_template("login/login.html")


@public_bp.route("/register", methods=["GET", "POST"])
def register():
    if session.get("user_id"):
        return _redirect_by_role(session.get("role"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")

        if not name or not email or not password:
            flash("Name, email, and password are required.", "warning")
            return render_template("login/register.html")

        conn = get_db_connection()
        existing = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if existing:
            conn.close()
            flash("An account with this email already exists.", "danger")
            return render_template("login/register.html")

        conn.execute(
            "INSERT INTO users (name, email, password_hash, role, phone) VALUES (?, ?, ?, 'Citizen', ?)",
            (name, email, generate_password_hash(password), phone),
        )
        conn.commit()
        conn.close()

        flash("Registration successful! You can now log in.", "success")
        return redirect(url_for("public.login"))

    return render_template("login/register.html")


@public_bp.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("public.index"))