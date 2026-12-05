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


def _allowed_repair_file(filename):
    if "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in current_app.config["ALLOWED_EXTENSIONS"]


def _save_repair_photo(file_storage):
    if not file_storage or not file_storage.filename:
        return None
    if not _allowed_repair_file(file_storage.filename):
        return None
    safe_name = secure_filename(file_storage.filename)
    ext = safe_name.rsplit(".", 1)[1].lower()
    unique_name = f"{uuid.uuid4().hex}.{ext}"
    save_path = os.path.join(current_app.config["REPAIR_UPLOAD_FOLDER"], unique_name)
    file_storage.save(save_path)
    return f"uploads/repairs/{unique_name}"


@technician_bp.route("/dashboard")
@role_required("Technician")
def dashboard():
    conn = get_db_connection()
    tech_id = session["user_id"]

    tasks = conn.execute(
        """SELECT c.*, s.area_name, s.landmark,
                  a.id AS assignment_id, a.assigned_at, a.repair_notes, a.repair_photo
           FROM complaints c
           JOIN assignments a ON c.id = a.complaint_id
           LEFT JOIN streetlights s ON c.pole_id = s.pole_id
           WHERE a.technician_id = ?
           ORDER BY
             CASE c.status
               WHEN 'Assigned' THEN 1
               WHEN 'In Progress' THEN 2
               WHEN 'Awaiting Verification' THEN 3
               ELSE 4
             END,
             c.id DESC""",
        (tech_id,),
    ).fetchall()

    assigned_count = sum(1 for t in tasks if t["status"] == "Assigned")
    in_progress_count = sum(1 for t in tasks if t["status"] == "In Progress")
    awaiting_count = sum(1 for t in tasks if t["status"] == "Awaiting Verification")
    resolved_count = sum(1 for t in tasks if t["status"] == "Resolved")

    conn.close()

    return render_template(
        "dashboard/technician_dashboard.html",
        tasks=tasks,
        assigned_count=assigned_count,
        in_progress_count=in_progress_count,
        awaiting_count=awaiting_count,
        resolved_count=resolved_count,
    )


@technician_bp.route("/repair/<int:complaint_id>", methods=["GET", "POST"])
@role_required("Technician")
def update_repair(complaint_id):
    conn = get_db_connection()
    tech_id = session["user_id"]

    task = conn.execute(
        """SELECT c.*, s.area_name, s.landmark,
                  a.id AS assignment_id, a.technician_id, a.repair_notes, a.repair_photo
           FROM complaints c
           JOIN assignments a ON c.id = a.complaint_id
           LEFT JOIN streetlights s ON c.pole_id = s.pole_id
           WHERE c.id = ? AND a.technician_id = ?""",
        (complaint_id, tech_id),
    ).fetchone()

    if not task:
        conn.close()
        flash("Assigned task not found for your account.", "danger")
        return redirect(url_for("technician.dashboard"))

    if request.method == "POST":
        next_status = request.form.get("status", "In Progress").strip()
        repair_notes = request.form.get("repair_notes", "").strip()

        if next_status not in ("In Progress", "Awaiting Verification"):
            next_status = "In Progress"

        uploaded_photo = request.files.get("repair_photo")
        new_photo_rel = _save_repair_photo(uploaded_photo)
        if uploaded_photo and uploaded_photo.filename and not new_photo_rel:
            conn.close()
            flash("Unsupported image format. Allowed: PNG, JPG, JPEG, WEBP.", "warning")
            return render_template("repair/update_repair.html", task=task)

        final_photo_rel = new_photo_rel or task["repair_photo"]
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        conn.execute(
            """UPDATE assignments
               SET repair_notes = ?, repair_photo = ?,
                   completed_at = CASE WHEN ? = 'Awaiting Verification' THEN ? ELSE completed_at END
               WHERE complaint_id = ? AND technician_id = ?""",
            (repair_notes, final_photo_rel, next_status, now_str, complaint_id, tech_id),
        )
        conn.execute(
            "UPDATE complaints SET status = ?, updated_at = ? WHERE id = ?",
            (next_status, now_str, complaint_id),
        )
        conn.commit()
        conn.close()

        flash(f"Updated ticket {task['ticket_code']} to '{next_status}'.", "success")
        return redirect(url_for("technician.dashboard"))

    conn.close()
    return render_template("repair/update_repair.html", task=task)