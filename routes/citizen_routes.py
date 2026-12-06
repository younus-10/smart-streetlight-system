import os
import re
import uuid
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
from services.complaint_service import create_or_group_complaint

citizen_bp = Blueprint("citizen", __name__, url_prefix="/citizen")


def _allowed_file(filename):
    if "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    allowed = current_app.config.get("ALLOWED_EXTENSIONS", {"png", "jpg", "jpeg", "webp"})
    return ext in allowed


def _save_fault_photo(file_storage):
    if not file_storage or not file_storage.filename:
        return None
    if not _allowed_file(file_storage.filename):
        return None
    safe_name = secure_filename(file_storage.filename)
    ext = safe_name.rsplit(".", 1)[1].lower()
    unique_name = f"{uuid.uuid4().hex}.{ext}"
    upload_dir = current_app.config.get(
        "FAULT_UPLOAD_FOLDER",
        os.path.join(current_app.root_path, "static", "uploads", "faults"),
    )
    os.makedirs(upload_dir, exist_ok=True)
    save_path = os.path.join(upload_dir, unique_name)
    file_storage.save(save_path)
    return f"uploads/faults/{unique_name}"


def _row_get(row, *keys, default=None):
    if not row:
        return default
    row_keys = row.keys()
    for key in keys:
        if key in row_keys:
            return row[key]
    return default


def _next_pole_id(conn):
    rows = conn.execute("SELECT pole_id FROM streetlights").fetchall()
    max_num = 0
    for r in rows:
        match = re.search(r"(\d+)$", (r["pole_id"] or "").strip())
        if match:
            max_num = max(max_num, int(match.group(1)))
    while True:
        max_num += 1
        candidate = f"SL-{max_num:03d}"
        exists = conn.execute(
            "SELECT 1 FROM streetlights WHERE pole_id = ?", (candidate,)
        ).fetchone()
        if not exists:
            return candidate


def _generate_qr_file(pole_id):
    try:
        import qrcode
    except ImportError:
        return None

    qr_dir = current_app.config.get(
        "QR_CODE_FOLDER",
        os.path.join(current_app.root_path, "static", "qrcodes"),
    )
    os.makedirs(qr_dir, exist_ok=True)
    target_url = url_for("citizen.report_fault", pole_id=pole_id, _external=True)
    filename = f"{pole_id}.png"
    file_path = os.path.join(qr_dir, filename)
    img = qrcode.make(target_url)
    img.save(file_path)
    return filename


def _insert_citizen_pole(conn, lat, lon, area, address):
    pole_id = _next_pole_id(conn)
    clean_area = (area or "").strip() or "Current Location"
    clean_address = (address or "").strip() or f"GPS ({lat:.6f}, {lon:.6f})"
    qr_filename = _generate_qr_file(pole_id)

    cols = [col[1] for col in conn.execute("PRAGMA table_info(streetlights)").fetchall()]
    status_col = "pole_status" if "pole_status" in cols else ("status" if "status" in cols else None)

    if status_col and "qr_code" in cols:
        conn.execute(
            f"""INSERT INTO streetlights (pole_id, area, address, latitude, longitude, qr_code, {status_col})
                VALUES (?, ?, ?, ?, ?, ?, 'Faulty')""",
            (pole_id, clean_area, clean_address, lat, lon, qr_filename),
        )
    elif status_col:
        conn.execute(
            f"""INSERT INTO streetlights (pole_id, area, address, latitude, longitude, {status_col})
                VALUES (?, ?, ?, ?, ?, 'Faulty')""",
            (pole_id, clean_area, clean_address, lat, lon),
        )
    else:
        conn.execute(
            """INSERT INTO streetlights (pole_id, area, address, latitude, longitude)
                VALUES (?, ?, ?, ?, ?)""",
            (pole_id, clean_area, clean_address, lat, lon),
        )
    return pole_id


@citizen_bp.route("/dashboard")
@role_required("Citizen")
def dashboard():
    conn = get_db_connection()
    user_id = session["user_id"]

    my_total = conn.execute(
        "SELECT COUNT(*) FROM complaints WHERE user_id = ?", (user_id,)
    ).fetchone()[0]
    my_open = conn.execute(
        "SELECT COUNT(*) FROM complaints WHERE user_id = ? AND status NOT IN ('Resolved', 'Closed')",
        (user_id,),
    ).fetchone()[0]
    my_resolved = conn.execute(
        "SELECT COUNT(*) FROM complaints WHERE user_id = ? AND status IN ('Resolved', 'Closed')",
        (user_id,),
    ).fetchone()[0]
    recent = conn.execute(
        """SELECT c.*, COALESCE(s.area, '') AS area_name
           FROM complaints c
           LEFT JOIN streetlights s ON c.pole_id = s.pole_id
           WHERE c.user_id = ?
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
        add_new_pole = request.form.get("add_new_pole") == "1"
        pole_id = request.form.get("pole_id", "").strip().upper()
        fault_type = request.form.get("fault_type", "").strip()
        description = request.form.get("description", "").strip()

        if not fault_type:
            conn.close()
            flash("Please choose a fault type.", "warning")
            return render_template(
                "report_fault/report_fault.html", poles=poles, selected_pole=pole_id
            )

        if not description:
            description = f"Reported via {request.form.get('area', 'current location').strip() or 'current location'}."

        photo_rel_path = _save_fault_photo(request.files.get("fault_photo"))
        if (
            request.files.get("fault_photo")
            and request.files["fault_photo"].filename
            and not photo_rel_path
        ):
            conn.close()
            flash("Unsupported image format. Allowed: PNG, JPG, JPEG, WEBP.", "warning")
            return render_template(
                "report_fault/report_fault.html", poles=poles, selected_pole=pole_id
            )

        if add_new_pole or not poles:
            raw_lat = (request.form.get("latitude") or "").strip()
            raw_lon = (request.form.get("longitude") or "").strip()
            area = (request.form.get("area") or "").strip()
            address = (request.form.get("address") or "").strip()

            try:
                lat = float(raw_lat)
                lon = float(raw_lon)
                if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
                    raise ValueError("Out of range")
            except (TypeError, ValueError):
                conn.close()
                flash(
                    "Please capture or enter valid current GPS coordinates (latitude and longitude).",
                    "warning",
                )
                return render_template(
                    "report_fault/report_fault.html", poles=poles, selected_pole=pole_id
                )

            pole_id = _insert_citizen_pole(conn, lat, lon, area, address)
        else:
            pole = conn.execute(
                "SELECT * FROM streetlights WHERE pole_id = ?", (pole_id,)
            ).fetchone()
            if not pole:
                conn.close()
                flash(
                    f"Pole '{pole_id}' was not found. Select an existing pole or check 'Add New Pole at My Current Location'.",
                    "danger",
                )
                return render_template(
                    "report_fault/report_fault.html", poles=poles, selected_pole=pole_id
                )

            pole_cols = [
                col[1] for col in conn.execute("PRAGMA table_info(streetlights)").fetchall()
            ]
            if "pole_status" in pole_cols:
                conn.execute(
                    "UPDATE streetlights SET pole_status = 'Faulty' WHERE pole_id = ?",
                    (pole_id,),
                )
            elif "status" in pole_cols:
                conn.execute(
                    "UPDATE streetlights SET status = 'Faulty' WHERE pole_id = ?",
                    (pole_id,),
                )

        complaint_id, is_duplicate = create_or_group_complaint(
            conn=conn,
            user_id=session["user_id"],
            pole_id=pole_id,
            fault_type=fault_type,
            description=description,
            photo=photo_rel_path,
        )

        conn.commit()
        conn.close()

        if add_new_pole or not poles:
            flash(
                f"Added new pole {pole_id} at your current location and created ticket {complaint_id}.",
                "success",
            )
        elif is_duplicate:
            flash(
                f"An open complaint ({complaint_id}) already exists for {pole_id}. Grouped your report.",
                "info",
            )
        else:
            flash(f"Fault reported! Your tracking ID is {complaint_id}.", "success")

        return redirect(url_for("citizen.track_complaint", ticket_code=complaint_id))

    conn.close()
    return render_template(
        "report_fault/report_fault.html", poles=poles, selected_pole=selected_pole
    )


@citizen_bp.route("/my-complaints")
@role_required("Citizen")
def my_complaints():
    conn = get_db_connection()
    rows = conn.execute(
        """SELECT c.*, COALESCE(s.area, '') AS area_name
           FROM complaints c
           LEFT JOIN streetlights s ON c.pole_id = s.pole_id
           WHERE c.user_id = ?
           ORDER BY c.created_at DESC""",
        (session["user_id"],),
    ).fetchall()
    conn.close()
    return render_template("track/my_complaints.html", complaints=rows)


@citizen_bp.route("/track", methods=["GET", "POST"])
@role_required("Citizen")
def track_complaint():
    code = (
        request.args.get("ticket_code")
        or request.args.get("complaint_id")
        or ""
    ).strip().upper()
    if request.method == "POST":
        code = (
            request.form.get("ticket_code")
            or request.form.get("complaint_id")
            or ""
        ).strip().upper()

    complaint = None
    assignment = None
    history = []

    if code:
        conn = get_db_connection()
        user_pk = (
            "user_id"
            if any(col[1] == "user_id" for col in conn.execute("PRAGMA table_info(users)").fetchall())
            else "id"
        )
        complaint_cols = [
            col[1] for col in conn.execute("PRAGMA table_info(complaints)").fetchall()
        ]
        lookup_col = "complaint_id" if "complaint_id" in complaint_cols else "ticket_code"

        complaint = conn.execute(
            f"""SELECT c.*, COALESCE(s.area, '') AS area_name,
                       COALESCE(s.address, '') AS landmark,
                       s.latitude AS latitude, s.longitude AS longitude,
                       u.name AS citizen_name
                FROM complaints c
                LEFT JOIN streetlights s ON c.pole_id = s.pole_id
                LEFT JOIN users u ON c.user_id = u.{user_pk}
                WHERE UPPER(c.{lookup_col}) = ?""",
            (code,),
        ).fetchone()

        if complaint:
            cid_val = _row_get(complaint, "complaint_id", "id")
            assignment = conn.execute(
                f"""SELECT a.*, t.name AS technician_name
                    FROM assignments a
                    LEFT JOIN users t ON a.technician_id = t.{user_pk}
                    WHERE a.complaint_id = ?
                    ORDER BY a.assignment_id DESC LIMIT 1""",
                (cid_val,),
            ).fetchone()

            history = conn.execute(
                f"""SELECT h.*, u.name AS updated_by_name
                    FROM complaint_history h
                    LEFT JOIN users u ON h.updated_by = u.{user_pk}
                    WHERE h.complaint_id = ?
                    ORDER BY h.history_id DESC""",
                (cid_val,),
            ).fetchall()
        else:
            flash(f"No complaint found with ID '{code}'.", "warning")
        conn.close()

    return render_template(
        "track/track_complaint.html",
        ticket_code=code,
        complaint=complaint,
        assignment=assignment,
        history=history,
    )