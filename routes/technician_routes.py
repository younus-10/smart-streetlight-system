import os
import uuid
from datetime import datetime
from flask import (
    Blueprint,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.utils import secure_filename
from auth import role_required
from database import get_db_connection

technician_bp = Blueprint("technician", __name__, url_prefix="/technician")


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


def _allowed_repair_file(filename):
    if "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    allowed = current_app.config.get("ALLOWED_EXTENSIONS", {"png", "jpg", "jpeg", "webp"})
    return ext in allowed


def _save_repair_photo(file_storage):
    if not file_storage or not file_storage.filename:
        return None
    if not _allowed_repair_file(file_storage.filename):
        return None
    safe_name = secure_filename(file_storage.filename)
    ext = safe_name.rsplit(".", 1)[1].lower()
    unique_name = f"{uuid.uuid4().hex}.{ext}"
    upload_folder = current_app.config.get(
        "REPAIR_UPLOAD_FOLDER",
        os.path.join(current_app.static_folder, "uploads", "repairs"),
    )
    os.makedirs(upload_folder, exist_ok=True)
    save_path = os.path.join(upload_folder, unique_name)
    file_storage.save(save_path)
    return f"uploads/repairs/{unique_name}"


@technician_bp.route("/dashboard")
@role_required("Technician")
def dashboard():
    conn = get_db_connection()
    tech_id = session["user_id"]

    pole_cols = _table_columns(conn, "streetlights")
    pole_area_col = _pick_col(pole_cols, "area", "area_name", "location", default_sql="''")
    pole_addr_col = _pick_col(pole_cols, "address", "landmark", default_sql="''")
    s_area_expr = f"s.{pole_area_col}" if pole_area_col in pole_cols else "''"
    s_addr_expr = f"s.{pole_addr_col}" if pole_addr_col in pole_cols else "''"

    comp_cols = _table_columns(conn, "complaints")
    comp_pk = "complaint_id" if "complaint_id" in comp_cols else "id"
    comp_order = "c.created_at DESC" if "created_at" in comp_cols else "c.rowid DESC"

    assign_cols = _table_columns(conn, "assignments")
    assign_pk = "assignment_id" if "assignment_id" in assign_cols else "id"
    assigned_dt_col = "assigned_date" if "assigned_date" in assign_cols else "assigned_at"
    notes_col = _pick_col(assign_cols, "remarks", "repair_notes", default_sql="''")
    photo_col = _pick_col(assign_cols, "after_photo", "repair_photo", default_sql="''")

    a_assigned_expr = f"a.{assigned_dt_col}" if assigned_dt_col in assign_cols else "''"
    a_notes_expr = f"a.{notes_col}" if notes_col in assign_cols else "''"
    a_photo_expr = f"a.{photo_col}" if photo_col in assign_cols else "''"

    query = (
        f"SELECT c.*, "
        f"c.{comp_pk} AS id, "
        f"c.{comp_pk} AS ticket_code, "
        f"COALESCE({s_area_expr}, '') AS area_name, "
        f"COALESCE({s_addr_expr}, '') AS landmark, "
        f"a.{assign_pk} AS assignment_id, "
        f"COALESCE({a_assigned_expr}, '') AS assigned_at, "
        f"COALESCE({a_notes_expr}, '') AS repair_notes, "
        f"COALESCE({a_photo_expr}, '') AS repair_photo "
        f"FROM complaints c "
        f"JOIN assignments a ON CAST(c.{comp_pk} AS TEXT) = CAST(a.complaint_id AS TEXT) "
        f"LEFT JOIN streetlights s ON c.pole_id = s.pole_id "
        f"WHERE a.technician_id = ? "
        f"ORDER BY CASE c.status "
        f"WHEN 'Assigned' THEN 1 "
        f"WHEN 'In Progress' THEN 2 "
        f"WHEN 'Awaiting Verification' THEN 3 "
        f"ELSE 4 END, {comp_order}"
    )
    tasks = conn.execute(query, (tech_id,)).fetchall()

    assigned_count = sum(1 for t in tasks if t["status"] == "Assigned")
    in_progress_count = sum(1 for t in tasks if t["status"] == "In Progress")
    awaiting_count = sum(1 for t in tasks if t["status"] == "Awaiting Verification")
    resolved_count = sum(1 for t in tasks if t["status"] in ("Resolved", "Closed"))

    conn.close()

    return render_template(
        "dashboard/technician_dashboard.html",
        tasks=tasks,
        assigned_count=assigned_count,
        in_progress_count=in_progress_count,
        awaiting_count=awaiting_count,
        resolved_count=resolved_count,
    )


@technician_bp.route("/repair/<complaint_id>", methods=["GET", "POST"])
@role_required("Technician")
def update_repair(complaint_id):
    conn = get_db_connection()
    tech_id = session["user_id"]

    pole_cols = _table_columns(conn, "streetlights")
    pole_area_col = _pick_col(pole_cols, "area", "area_name", "location", default_sql="''")
    pole_addr_col = _pick_col(pole_cols, "address", "landmark", default_sql="''")
    s_area_expr = f"s.{pole_area_col}" if pole_area_col in pole_cols else "''"
    s_addr_expr = f"s.{pole_addr_col}" if pole_addr_col in pole_cols else "''"

    comp_cols = _table_columns(conn, "complaints")
    comp_pk = "complaint_id" if "complaint_id" in comp_cols else "id"

    assign_cols = _table_columns(conn, "assignments")
    assign_pk = "assignment_id" if "assignment_id" in assign_cols else "id"
    notes_col = _pick_col(assign_cols, "remarks", "repair_notes", default_sql="''")
    photo_col = _pick_col(assign_cols, "after_photo", "repair_photo", default_sql="''")
    comp_dt_col = "completion_date" if "completion_date" in assign_cols else "completed_at"

    a_notes_expr = f"a.{notes_col}" if notes_col in assign_cols else "''"
    a_photo_expr = f"a.{photo_col}" if photo_col in assign_cols else "''"

    task_query = (
        f"SELECT c.*, "
        f"c.{comp_pk} AS id, "
        f"c.{comp_pk} AS ticket_code, "
        f"COALESCE({s_area_expr}, '') AS area_name, "
        f"COALESCE({s_addr_expr}, '') AS landmark, "
        f"a.{assign_pk} AS assignment_id, "
        f"a.technician_id, "
        f"COALESCE({a_notes_expr}, '') AS repair_notes, "
        f"COALESCE({a_photo_expr}, '') AS repair_photo "
        f"FROM complaints c "
        f"JOIN assignments a ON CAST(c.{comp_pk} AS TEXT) = CAST(a.complaint_id AS TEXT) "
        f"LEFT JOIN streetlights s ON c.pole_id = s.pole_id "
        f"WHERE CAST(c.{comp_pk} AS TEXT) = ? AND a.technician_id = ?"
    )
    task = conn.execute(task_query, (str(complaint_id), tech_id)).fetchone()

    if not task:
        conn.close()
        flash("Assigned task not found for your account.", "danger")
        return redirect(url_for("technician.dashboard"))

    if request.method == "POST":
        old_status = task["status"]
        next_status = request.form.get("status", "In Progress").strip()
        repair_notes = request.form.get("repair_notes", "").strip()

        if next_status not in ("In Progress", "Awaiting Verification"):
            next_status = "In Progress"

        uploaded_photo = request.files.get("repair_photo") or request.files.get("after_photo")
        new_photo_rel = _save_repair_photo(uploaded_photo)
        if uploaded_photo and uploaded_photo.filename and not new_photo_rel:
            conn.close()
            flash("Unsupported image format. Allowed: PNG, JPG, JPEG, WEBP.", "warning")
            return render_template("repair/update_repair.html", task=task)

        final_photo_rel = new_photo_rel or task["repair_photo"]
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        set_clauses = []
        params = []
        if notes_col in assign_cols:
            set_clauses.append(f"{notes_col} = ?")
            params.append(repair_notes)
        if photo_col in assign_cols:
            set_clauses.append(f"{photo_col} = ?")
            params.append(final_photo_rel)
        if comp_dt_col in assign_cols:
            set_clauses.append(
                f"{comp_dt_col} = CASE WHEN ? = 'Awaiting Verification' THEN ? ELSE {comp_dt_col} END"
            )
            params.extend([next_status, now_str])

        if set_clauses:
            params.extend([str(task["id"]), tech_id])
            update_assign_sql = (
                f"UPDATE assignments SET {', '.join(set_clauses)} "
                f"WHERE CAST(complaint_id AS TEXT) = ? AND technician_id = ?"
            )
            conn.execute(update_assign_sql, params)

        conn.execute(
            f"UPDATE complaints SET status = ?, updated_at = ? WHERE CAST({comp_pk} AS TEXT) = ?",
            (next_status, now_str, str(task["id"])),
        )

        _log_complaint_history(
            conn,
            task["id"],
            old_status,
            next_status,
            repair_notes or f"Status updated to {next_status} by Technician",
            tech_id,
            now_str,
        )

        conn.commit()
        conn.close()

        flash(f"Updated ticket {task['ticket_code']} to '{next_status}'.", "success")
        return redirect(url_for("technician.dashboard"))

    conn.close()
    return render_template("repair/update_repair.html", task=task)