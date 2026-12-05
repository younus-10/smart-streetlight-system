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

citizen_bp = Blueprint("citizen", __name__, url_prefix="/citizen")


def _allowed_file(filename):
    if "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in current_app.config["ALLOWED_EXTENSIONS"]


def _save_fault_photo(file_storage):
    if not file_storage or not file_storage.filename:
        return None
    if not _allowed_file(file_storage.filename):
        return None
    safe_name = secure_filename(file_storage.filename)
    ext = safe_name.rsplit(".", 1)[1].lower()
    unique_name = f"{uuid.uuid4().hex}.{ext}"
    save_path = os.path.join(current_app.config["FAULT_UPLOAD_FOLDER"], unique_name)
    file_storage.save(save_path)
    return f"uploads/faults/{unique_name}"


@citizen_bp.route("/dashboard")
@role_required("Citizen")
def dashboard():
    conn = get_db_connection()
    user_id = session["user_id"]

    my_total = conn.execute(
        "SELECT COUNT(*) FROM complaints WHERE citizen_id = ?", (user_id,)
    ).fetchone()[0]
    my_open = conn.execute(
        "SELECT COUNT(*) FROM complaints WHERE citizen_id = ? AND status != 'Resolved'",
        (user_id,),
    ).fetchone()[0]
    my_resolved = conn.execute(
        "SELECT COUNT(*) FROM complaints WHERE citizen_id = ? AND status = 'Resolved'",
        (user_id,),
    ).fetchone()[0]
    recent = conn.execute(
        """SELECT c.*, s.area_name
           FROM complaints c
           LEFT JOIN streetlights s ON c.pole_id = s.pole_id
           WHERE c.citizen_id = ?
           ORDER BY c.created_at DESC LIMIT 5""",
        (user_id,),
    ).fetchall()
    conn.close()

    return render_template(
        "dashboard/citizen_dashboard.html",
        my_total=my_total,
        my_open=my_open,
        my_resolved=my_resolved,
        recent=recent,
    )


@citizen_bp.route("/report", methods=["GET", "POST"])
@role_required("Citizen")
def report_fault():
    conn = get_db_connection()
    poles = conn.execute("SELECT * FROM streetlights ORDER BY pole_id").fetchall()
    selected_pole = request.args.get("pole_id", "").strip().upper()

    if request.method == "POST":
        pole_id = request.form.get("pole_id", "").strip().upper()
        fault_type = request.form.get("fault_type", "").strip()
        description = request.form.get("description", "").strip()
        lat_raw = request.form.get("latitude", "").strip()
        lon_raw = request.form.get("longitude", "").strip()

        pole = conn.execute(
            "SELECT * FROM streetlights WHERE pole_id = ?", (pole_id,)
        ).fetchone()
        if not pole:
            conn.close()
            flash(f"Pole '{pole_id}' was not found. Please select or enter a valid Pole ID.", "danger")
            return render_template("report_fault/report_fault.html", poles=poles, selected_pole=pole_id)

        if not fault_type:
            conn.close()
            flash("Please choose a fault type.", "warning")
            return render_template("report_fault/report_fault.html", poles=poles, selected_pole=pole_id)

        # Use browser GPS if provided; otherwise fall back to registered pole coordinates
        try:
            lat = float(lat_raw) if lat_raw else pole["latitude"]
            lon = float(lon_raw) if lon_raw else pole["longitude"]
        except ValueError:
            lat, lon = pole["latitude"], pole["longitude"]

        photo_rel_path = _save_fault_photo(request.files.get("fault_photo"))
        if request.files.get("fault_photo") and request.files["fault_photo"].filename and not photo_rel_path:
            conn.close()
            flash("Unsupported image format. Allowed: PNG, JPG, JPEG, WEBP.", "warning")
            return render_template("report_fault/report_fault.html", poles=poles, selected_pole=pole_id)

        # Group duplicate reports if an unresolved complaint already exists for this pole
        existing_open = conn.execute(
            """SELECT * FROM complaints
               WHERE pole_id = ? AND status != 'Resolved'
               ORDER BY id DESC LIMIT 1""",
            (pole_id,),
        ).fetchone()

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if existing_open:
            new_count = existing_open["report_count"] + 1
            extra_note = f"\n[Additional report by citizen #{session['user_id']}]: {description}" if description else ""
            updated_desc = (existing_open["description"] or "") + extra_note
            updated_photo = photo_rel_path or existing_open["fault_photo"]

            conn.execute(
                """UPDATE complaints
                   SET report_count = ?, description = ?, fault_photo = ?, updated_at = ?
                   WHERE id = ?""",
                (new_count, updated_desc, updated_photo, now_str, existing_open["id"]),
            )
            conn.execute(
                "UPDATE streetlights SET status = 'Faulty' WHERE pole_id = ?", (pole_id,)
            )
            conn.commit()
            ticket = existing_open["ticket_code"]
            conn.close()
            flash(
                f"An open complaint ({ticket}) already exists for {pole_id}. Grouped your report (Total reports: {new_count}).",
                "info",
            )
            return redirect(url_for("citizen.track_complaint", ticket_code=ticket))

        ticket_code = f"CMP-{uuid.uuid4().hex[:6].upper()}"
        conn.execute(
            """INSERT INTO complaints
               (ticket_code, pole_id, citizen_id, fault_type, description, fault_photo,
                latitude, longitude, status, priority, report_count, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Pending', 'Normal', 1, ?, ?)""",
            (
                ticket_code,
                pole_id,
                session["user_id"],
                fault_type,
                description,
                photo_rel_path,
                lat,
                lon,
                now_str,
                now_str,
            ),
        )
        conn.execute(
            "UPDATE streetlights SET status = 'Faulty' WHERE pole_id = ?", (pole_id,)
        )
        conn.commit()
        conn.close()

        flash(f"Fault reported! Your tracking ticket is {ticket_code}.", "success")
        return redirect(url_for("citizen.track_complaint", ticket_code=ticket_code))

    conn.close()
    return render_template("report_fault/report_fault.html", poles=poles, selected_pole=selected_pole)


@citizen_bp.route("/my-complaints")
@role_required("Citizen")
def my_complaints():
    conn = get_db_connection()
    rows = conn.execute(
        """SELECT c.*, s.area_name
           FROM complaints c
           LEFT JOIN streetlights s ON c.pole_id = s.pole_id
           WHERE c.citizen_id = ?
           ORDER BY c.created_at DESC""",
        (session["user_id"],),
    ).fetchall()
    conn.close()
    return render_template("track/my_complaints.html", complaints=rows)


@citizen_bp.route("/track", methods=["GET", "POST"])
@role_required("Citizen")
def track_complaint():
    ticket_code = request.args.get("ticket_code", "").strip().upper()
    if request.method == "POST":
        ticket_code = request.form.get("ticket_code", "").strip().upper()

    complaint = None
    assignment = None
    if ticket_code:
        conn = get_db_connection()
        complaint = conn.execute(
            """SELECT c.*, s.area_name, s.landmark, u.name AS citizen_name
               FROM complaints c
               LEFT JOIN streetlights s ON c.pole_id = s.pole_id
               LEFT JOIN users u ON c.citizen_id = u.id
               WHERE c.ticket_code = ?""",
            (ticket_code,),
        ).fetchone()
        if complaint:
            assignment = conn.execute(
                """SELECT a.*, t.name AS technician_name
                   FROM assignments a
                   LEFT JOIN users t ON a.technician_id = t.id
                   WHERE a.complaint_id = ?""",
                (complaint["id"],),
            ).fetchone()
        conn.close()
        if not complaint:
            flash(f"No complaint found with ticket code '{ticket_code}'.", "warning")

    return render_template(
        "track/track_complaint.html",
        ticket_code=ticket_code,
        complaint=complaint,
        assignment=assignment,
    )