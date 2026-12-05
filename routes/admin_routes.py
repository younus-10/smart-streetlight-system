from datetime import datetime
from flask import Blueprint, flash, redirect, render_template, request, url_for
from auth import role_required
from database import get_db_connection

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.route("/dashboard")
@role_required("Admin")
def dashboard():
    conn = get_db_connection()

    poles = conn.execute(
        "SELECT * FROM streetlights ORDER BY pole_id ASC"
    ).fetchall()

    complaints = conn.execute(
        """SELECT c.*, s.area_name, s.landmark,
                  u.name AS citizen_name,
                  a.technician_id, a.repair_notes, a.repair_photo,
                  t.name AS technician_name
           FROM complaints c
           LEFT JOIN streetlights s ON c.pole_id = s.pole_id
           LEFT JOIN users u ON c.citizen_id = u.id
           LEFT JOIN assignments a ON c.id = a.complaint_id
           LEFT JOIN users t ON a.technician_id = t.id
           ORDER BY c.id DESC"""
    ).fetchall()

    technicians = conn.execute(
        "SELECT id, name, email FROM users WHERE role = 'Technician' ORDER BY name ASC"
    ).fetchall()

    total_poles = len(poles)
    faulty_poles = sum(1 for p in poles if p["status"] == "Faulty")
    pending_count = sum(1 for c in complaints if c["status"] == "Pending")
    active_work = sum(
        1 for c in complaints if c["status"] in ("Assigned", "In Progress", "Awaiting Verification")
    )
    resolved_count = sum(1 for c in complaints if c["status"] == "Resolved")

    conn.close()

    return render_template(
        "dashboard/admin_dashboard.html",
        poles=poles,
        complaints=complaints,
        technicians=technicians,
        total_poles=total_poles,
        faulty_poles=faulty_poles,
        pending_count=pending_count,
        active_work=active_work,
        resolved_count=resolved_count,
    )


@admin_bp.route("/assign/<int:complaint_id>", methods=["POST"])
@role_required("Admin")
def assign_complaint(complaint_id):
    technician_id = request.form.get("technician_id", type=int)
    priority = request.form.get("priority", "Normal").strip()
    if priority not in ("Normal", "High", "Urgent"):
        priority = "Normal"

    if not technician_id:
        flash("Please choose a technician before assigning.", "warning")
        return redirect(url_for("admin.dashboard"))

    conn = get_db_connection()
    complaint = conn.execute(
        "SELECT id, ticket_code, pole_id, status FROM complaints WHERE id = ?",
        (complaint_id,),
    ).fetchone()
    tech = conn.execute(
        "SELECT id, name FROM users WHERE id = ? AND role = 'Technician'",
        (technician_id,),
    ).fetchone()

    if not complaint or not tech:
        conn.close()
        flash("Complaint or technician not found.", "danger")
        return redirect(url_for("admin.dashboard"))

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    existing = conn.execute(
        "SELECT id FROM assignments WHERE complaint_id = ?",
        (complaint_id,),
    ).fetchone()

    if existing:
        conn.execute(
            "UPDATE assignments SET technician_id = ?, assigned_at = ? WHERE complaint_id = ?",
            (technician_id, now_str, complaint_id),
        )
    else:
        conn.execute(
            "INSERT INTO assignments (complaint_id, technician_id, assigned_at) VALUES (?, ?, ?)",
            (complaint_id, technician_id, now_str),
        )

    new_status = "Assigned" if complaint["status"] == "Pending" else complaint["status"]
    conn.execute(
        "UPDATE complaints SET priority = ?, status = ?, updated_at = ? WHERE id = ?",
        (priority, new_status, now_str, complaint_id),
    )
    conn.execute(
        "UPDATE streetlights SET status = 'Faulty' WHERE pole_id = ?",
        (complaint["pole_id"],),
    )
    conn.commit()
    conn.close()

    flash(f"Assigned {complaint['ticket_code']} to {tech['name']} ({priority}).", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/resolve/<int:complaint_id>", methods=["POST"])
@role_required("Admin")
def resolve_complaint(complaint_id):
    conn = get_db_connection()
    complaint = conn.execute(
        "SELECT id, ticket_code, pole_id FROM complaints WHERE id = ?",
        (complaint_id,),
    ).fetchone()

    if not complaint:
        conn.close()
        flash("Complaint not found.", "danger")
        return redirect(url_for("admin.dashboard"))

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        "UPDATE complaints SET status = 'Resolved', resolved_at = ?, updated_at = ? WHERE id = ?",
        (now_str, now_str, complaint_id),
    )
    conn.execute(
        "UPDATE assignments SET completed_at = COALESCE(completed_at, ?) WHERE complaint_id = ?",
        (now_str, complaint_id),
    )

    remaining_open = conn.execute(
        """SELECT COUNT(*) AS cnt FROM complaints
           WHERE pole_id = ? AND status != 'Resolved'""",
        (complaint["pole_id"],),
    ).fetchone()["cnt"]

    if remaining_open == 0:
        conn.execute(
            "UPDATE streetlights SET status = 'Active' WHERE pole_id = ?",
            (complaint["pole_id"],),
        )

    conn.commit()
    conn.close()

    flash(f"Ticket {complaint['ticket_code']} marked as Resolved.", "success")
    return redirect(url_for("admin.dashboard"))