from functools import wraps
from flask import flash, redirect, session, url_for


def get_current_user():
    """Return basic session info for the currently logged-in user, or None."""
    user_id = session.get("user_id")
    if not user_id:
        return None
    return {
        "id": user_id,
        "name": session.get("user_name"),
        "role": session.get("role"),
    }


def login_required(view_func):
    """Redirect guests to the login page if they try to open a protected page."""
    @wraps(view_func)
    def wrapped_view(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please log in first to continue.", "warning")
            return redirect(url_for("public.login"))
        return view_func(*args, **kwargs)
    return wrapped_view


def role_required(*allowed_roles):
    """Allow access only if the logged-in user's role matches allowed_roles."""
    normalized_allowed = {r.strip().lower() for r in allowed_roles}

    def decorator(view_func):
        @wraps(view_func)
        def wrapped_view(*args, **kwargs):
            if not session.get("user_id"):
                flash("Please log in first to continue.", "warning")
                return redirect(url_for("public.login"))

            user_role = (session.get("role") or "").strip().lower()
            if user_role not in normalized_allowed:
                flash("You do not have permission to access that page.", "danger")
                if user_role == "admin":
                    return redirect(url_for("admin.dashboard"))
                if user_role == "technician":
                    return redirect(url_for("technician.dashboard"))
                return redirect(url_for("citizen.dashboard"))

            return view_func(*args, **kwargs)
        return wrapped_view
    return decorator