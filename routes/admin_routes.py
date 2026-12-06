from datetime import datetime
from flask import Blueprint, Response, flash, redirect, render_template, request, session, url_for
from auth import role_required
from database import get_db_connection
from services.analytics_service import (
    generate_complaints_csv,
    generate_summary_pdf_bytes,
    get_analytics_summary,
)

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def _table_columns(conn, table_name):
    return [col[1] for col in conn.execute(f"PRAGMA table_info({table_name})").fetchall()]


def _pick_col(cols, *candidates, default_sql="''"):
    for name in candidates:
        if name in cols:
            return name
    return default_sql


def _log_complaint_history(conn, complaint_id, old_status, new_status, note, user_id, timestamp_str):
    tables = [
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    ]
    if "complaint_history" not in tables:
        return

    hist_cols = _table_columns(conn, "complaint_history")
    insert_cols = []
    insert_vals = []

    if "complaint_id" in hist_cols:
        insert_cols.append("complaint_id")
        insert_vals.append(str(complaint_id))
    if "old_status" in hist_cols:
        insert_cols.append("old_status")
        insert_vals.append(old_status or "")
    if "new_status" in hist_cols:
        insert_cols.append("new_status")
        insert_vals.append(new_status)
    elif "status" in hist_cols:
        insert_cols.append("status")
        insert_vals.append(new_status)
    if "remarks" in hist_cols:
        insert_cols.append("remarks")
        insert_vals.append(note)
    elif "notes" in hist_cols:
        insert_cols.append("notes")
        insert_vals.append(note)
    elif "note" in hist_cols:
        insert_cols.append("note")
        insert_vals.append(note)
    elif "action" in hist_cols:
        insert_cols.append("action")
        insert_vals.append(note)
    if "updated_by" in hist_cols:
        insert_cols.append("updated_by")
        insert_vals.append(user_id)
    elif "changed_by" in hist_cols:
        insert_cols.append("changed_by")
        insert_vals.append(user_id)
    if "updated_at" in hist_cols:
        insert_cols.append("updated_at")
        insert_vals.append(timestamp_str)
    elif "changed_at" in hist_cols:
        insert_cols.append("changed_at")
        insert_vals.append(timestamp_str)
    elif "created_at" in hist_cols:
        insert_cols.append("created_at")
        insert_vals.append(timestamp_str)

    if insert_cols:
        placeholders = ", ".join(["?"] * len(insert_cols))
        conn.execute(
            f"INSERT INTO complaint_history ({', '.join(insert_cols)}) VALUES ({placeholders})",
            insert_vals,
        )


@admin_bp.route("/dashboard")
@role_required("Admin")
def dashboard():
    conn = get_db_connection()

    pole_cols = _table_columns(conn, "streetlights")
    pole_area_col = _pick_col(pole_cols, "area", "area_name", "location", default_sql="''")
    pole_addr_col = _pick_col(pole_cols, "address", "landmark", default_sql="''")
    pole_status_col = _pick_col(pole_cols, "pole_status", "status", default_sql="'Working'")
    pole_order_col = "pole_id" if "pole_id" in pole_cols else "rowid"

    poles = conn.execute(
        f"""SELECT *,
                   COALESCE({pole_area_col}, '') AS area_name,
                   COALESCE({pole_addr_col}, '') AS landmark,
                   COALESCE({pole_status_col}, 'Working') AS status
            FROM streetlights
            ORDER BY {pole_order_col} ASC"""
    ).fetchall()

    assign_cols = _table_columns(conn, "assignments")
    assign_notes_col = _pick_col(assign_cols, "remarks", "repair_notes", default_sql="''")
    assign_photo_col = _pick_col(assign_cols, "after_photo", "repair_photo", default_sql="''")
    assign_join_key = "a.complaint_id" if "complaint_id" in assign_cols else "NULL"

    comp_cols = _table_columns(conn, "complaints")
    comp_id_expr = "c.complaint_id" if "complaint_id" in comp_cols else "CAST(c.id AS TEXT)"
    comp_user_expr = "c.user_id" if "user_id" in comp_cols else "c.citizen_id"
    comp_order_expr = "c.created_at DESC" if "created_at" in comp_cols else "c.rowid DESC"

    user_cols = _table_columns(conn, "users")
    user_pk = "user_id" if "user_id" in user_cols else "id"

    s_area_expr = f"s.{pole_area_col}" if pole_area_col in pole_cols else "''"
    s_addr_expr = f"s.{pole_addr_col}" if pole_addr_col in pole_cols else "''"
    a_notes_expr = f"a.{assign_notes_col}" if assign_notes_col in assign_cols else "''"
    a_photo_expr = f"a.{assign_photo_col}" if assign_photo_col in assign_cols else "''"

    complaints = conn.execute(
        f"""SELECT c.*,
                   {comp_id_expr} AS id,
                   {comp_id_expr} AS ticket_code,
                   COALESCE({s_area_expr}, '') AS area_name,
                   COALESCE({s_addr_expr}, '') AS landmark,
                   u.name AS citizen_name,
                   a.technician_id,
                   COALESCE({a_notes_expr}, '') AS repair_notes,
                   COALESCE({a_photo_expr}, '') AS repair_photo,
                   t.name AS technician_name
            FROM complaints c
            LEFT JOIN streetlights s ON c.pole_id = s.pole_id
            LEFT JOIN users u ON {comp_user_expr} = u.{user_pk}
            LEFT JOIN assignments a ON {comp_id_expr} = {assign_join_key}
            LEFT JOIN users t ON a.technician_id = t.{user_pk}
            ORDER BY {comp_order_expr}"""
    ).fetchall()

    technicians = conn.execute(
        f"""SELECT {user_pk} AS id, {user_pk} AS user_id, name, email
            FROM users
            WHERE LOWER(role) = 'technician'
            ORDER BY name ASC"""
    ).fetchall()

    analytics = get_analytics_summary(conn)
    total_poles = len(poles)
    faulty_poles = sum(1 for p in poles if p["status"] == "Faulty")
    pending_count = sum(1 for c in complaints if c["status"] == "Pending")
    active_work = sum(
        1 for c in complaints if c["status"] in ("Assigned", "In Progress", "Awaiting Verification")
    )
    resolved_count = sum(1 for c in complaints if c["status"] in ("Resolved", "Closed"))

    conn.close()

    return render_template(
        "dashboard/admin_dashboard.html",
        poles=poles,
        complaints=complaints,
        technicians=technicians,
        analytics=analytics,
        total_poles=total_poles,
        faulty_poles=faulty_poles,
        pending_count=pending_count,
        active_work=active_work,
        resolved_count=resolved_count,
    )


@admin_bp.route("/assign/<complaint_id>", methods=["POST"])
@role_required("Admin")
def assign_complaint(complaint_id):
    technician_id = request.form.get("technician_id", type=int)
    priority = request.form.get("priority", "Normal").strip()
    if priority not in ("Normal", "Medium", "High", "Critical", "Urgent"):
        priority = "Normal"

    if not technician_id:
        flash("Please choose a technician before assigning.", "warning")
        return redirect(url_for("admin.dashboard"))

    conn = get_db_connection()
    user_cols = _table_columns(conn, "users")
    user_pk = "user_id" if "user_id" in user_cols else "id"
    comp_cols = _table_columns(conn, "complaints")
    comp_pk = "complaint_id" if "complaint_id" in comp_cols else "id"
    assign_cols = _table_columns(conn, "assignments")
    assign_pk = "assignment_id" if "assignment_id" in assign_cols else "id"
    assigned_dt_col = "assigned_date" if "assigned_date" in assign_cols else "assigned_at"

    complaint = conn.execute(
        f"SELECT {comp_pk} AS cid, pole_id, status FROM complaints WHERE CAST({comp_pk} AS TEXT) = ?",
        (str(complaint_id),),
    ).fetchone()
    tech = conn.execute(
        f"SELECT {user_pk} AS uid, name FROM users WHERE {user_pk} = ? AND LOWER(role) = 'technician'",
        (technician_id,),
    ).fetchone()

    if not complaint or not tech:
        conn.close()
        flash("Complaint or technician not found.", "danger")
        return redirect(url_for("admin.dashboard"))

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    existing = conn.execute(
        f"SELECT {assign_pk} FROM assignments WHERE CAST(complaint_id AS TEXT) = ?",
        (str(complaint["cid"]),),
    ).fetchone()

    if existing:
        conn.execute(
            f"UPDATE assignments SET technician_id = ?, {assigned_dt_col} = ? WHERE CAST(complaint_id AS TEXT) = ?",
            (technician_id, now_str, str(complaint["cid"])),
        )
    else:
        conn.execute(
            f"INSERT INTO assignments (complaint_id, technician_id, {assigned_dt_col}) VALUES (?, ?, ?)",
            (complaint["cid"], technician_id, now_str),
        )

    old_status = complaint["status"]
    new_status = "Assigned" if old_status == "Pending" else old_status
    conn.execute(
        f"UPDATE complaints SET priority = ?, status = ?, updated_at = ? WHERE CAST({comp_pk} AS TEXT) = ?",
        (priority, new_status, now_str, str(complaint["cid"])),
    )

    pole_cols = _table_columns(conn, "streetlights")
    pstatus_col = "pole_status" if "pole_status" in pole_cols else "status"
    conn.execute(
        f"UPDATE streetlights SET {pstatus_col} = 'Faulty' WHERE pole_id = ?",
        (complaint["pole_id"],),
    )

    _log_complaint_history(
        conn,
        complaint["cid"],
        old_status,
        new_status,
        f"Assigned to {tech['name']} (Priority: {priority})",
        session.get("user_id"),
        now_str,
    )

    conn.commit()
    conn.close()

    flash(f"Assigned {complaint['cid']} to {tech['name']} ({priority}).", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/resolve/<complaint_id>", methods=["POST"])
@role_required("Admin")
def resolve_complaint(complaint_id):
    conn = get_db_connection()
    comp_cols = _table_columns(conn, "complaints")
    comp_pk = "complaint_id" if "complaint_id" in comp_cols else "id"
    assign_cols = _table_columns(conn, "assignments")
    comp_dt_col = "completion_date" if "completion_date" in assign_cols else "completed_at"

    complaint = conn.execute(
        f"SELECT {comp_pk} AS cid, pole_id, status FROM complaints WHERE CAST({comp_pk} AS TEXT) = ?",
        (str(complaint_id),),
    ).fetchone()

    if not complaint:
        conn.close()
        flash("Complaint not found.", "danger")
        return redirect(url_for("admin.dashboard"))

    old_status = complaint["status"]
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if "resolved_at" in comp_cols:
        conn.execute(
            f"UPDATE complaints SET status = 'Resolved', resolved_at = ?, updated_at = ? WHERE CAST({comp_pk} AS TEXT) = ?",
            (now_str, now_str, str(complaint["cid"])),
        )
    else:
        conn.execute(
            f"UPDATE complaints SET status = 'Resolved', updated_at = ? WHERE CAST({comp_pk} AS TEXT) = ?",
            (now_str, str(complaint["cid"])),
        )

    conn.execute(
        f"UPDATE assignments SET {comp_dt_col} = COALESCE({comp_dt_col}, ?) WHERE CAST(complaint_id AS TEXT) = ?",
        (now_str, str(complaint["cid"])),
    )

    _log_complaint_history(
        conn,
        complaint["cid"],
        old_status,
        "Resolved",
        "Verified and marked resolved by Admin",
        session.get("user_id"),
        now_str,
    )

    remaining_open = conn.execute(
        """SELECT COUNT(*) AS cnt FROM complaints
           WHERE pole_id = ? AND status NOT IN ('Resolved', 'Closed')""",
        (complaint["pole_id"],),
    ).fetchone()["cnt"]

    if remaining_open == 0:
        pole_cols = _table_columns(conn, "streetlights")
        pstatus_col = "pole_status" if "pole_status" in pole_cols else "status"
        conn.execute(
            f"UPDATE streetlights SET {pstatus_col} = 'Working' WHERE pole_id = ?",
            (complaint["pole_id"],),
        )

    conn.commit()
    conn.close()

    flash(f"Ticket {complaint['cid']} marked as Resolved.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/export/csv")
@role_required("Admin")
def export_csv():
    conn = get_db_connection()
    csv_data = generate_complaints_csv(conn)
    conn.close()
    return Response(
        csv_data,
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=streetlight_complaints.csv"},
    )


@admin_bp.route("/export/pdf")
@role_required("Admin")
def export_pdf():
    conn = get_db_connection()
    summary = get_analytics_summary(conn)
    conn.close()
    pdf_bytes = generate_summary_pdf_bytes(summary)
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": "attachment; filename=streetlight_analytics_report.pdf"},
    )