import os
import qrcode
from flask import (
    Blueprint,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from auth import login_required, role_required
from database import get_db_connection

poles_qr_bp = Blueprint("poles_qr", __name__)


def _generate_qr_image(pole_id):
    """Create a QR PNG pointing to the fault report form pre-filled with pole_id."""
    report_url = url_for("citizen.report_fault", pole_id=pole_id, _external=True)
    filename = f"{pole_id}.png"
    full_path = os.path.join(current_app.config["QR_FOLDER"], filename)

    img = qrcode.make(report_url)
    img.save(full_path)
    return f"qrcodes/{filename}"


@poles_qr_bp.route("/poles", methods=["GET", "POST"])
@role_required("Admin")
def manage_poles():
    conn = get_db_connection()

    if request.method == "POST":
        pole_id = request.form.get("pole_id", "").strip().upper()
        area_name = request.form.get("area_name", "").strip()
        landmark = request.form.get("landmark", "").strip()
        lat_raw = request.form.get("latitude", "").strip()
        lon_raw = request.form.get("longitude", "").strip()

        if not pole_id or not area_name or not lat_raw or not lon_raw:
            flash("Pole ID, Area Name, Latitude, and Longitude are required.", "warning")
        else:
            try:
                lat = float(lat_raw)
                lon = float(lon_raw)
                qr_rel = _generate_qr_image(pole_id)
                conn.execute(
                    """INSERT INTO streetlights (pole_id, area_name, landmark, latitude, longitude, qr_path, status)
                       VALUES (?, ?, ?, ?, ?, ?, 'Active')""",
                    (pole_id, area_name, landmark, lat, lon, qr_rel),
                )
                conn.commit()
                flash(f"Pole {pole_id} added and QR code generated!", "success")
            except ValueError:
                flash("Latitude and Longitude must be valid numbers.", "danger")
            except Exception as exc:
                flash(f"Could not add pole (maybe {pole_id} already exists): {exc}", "danger")

    poles = conn.execute("SELECT * FROM streetlights ORDER BY pole_id").fetchall()
    conn.close()

    # Ensure every pole has a QR image generated on disk
    conn = get_db_connection()
    updated = False
    for p in poles:
        if not p["qr_path"]:
            qr_rel = _generate_qr_image(p["pole_id"])
            conn.execute(
                "UPDATE streetlights SET qr_path = ? WHERE id = ?", (qr_rel, p["id"])
            )
            updated = True
    if updated:
        conn.commit()
        poles = conn.execute("SELECT * FROM streetlights ORDER BY pole_id").fetchall()
    conn.close()

    return render_template("poles_qr/streetlights.html", poles=poles)


@poles_qr_bp.route("/qr-codes")
@role_required("Admin")
def qr_codes():
    conn = get_db_connection()
    poles = conn.execute("SELECT * FROM streetlights ORDER BY pole_id").fetchall()
    for p in poles:
        expected_rel = f"qrcodes/{p['pole_id']}.png"
        expected_abs = os.path.join(current_app.config["QR_FOLDER"], f"{p['pole_id']}.png")
        if not os.path.exists(expected_abs):
            _generate_qr_image(p["pole_id"])
        if p["qr_path"] != expected_rel:
            conn.execute("UPDATE streetlights SET qr_path = ? WHERE id = ?", (expected_rel, p["id"]))
    conn.commit()
    poles = conn.execute("SELECT * FROM streetlights ORDER BY pole_id").fetchall()
    conn.close()
    return render_template("poles_qr/qr_codes.html", poles=poles)


@poles_qr_bp.route("/scan", methods=["GET", "POST"])
@login_required
def qr_scanner():
    conn = get_db_connection()
    poles = conn.execute("SELECT * FROM streetlights ORDER BY pole_id").fetchall()
    conn.close()

    if request.method == "POST":
        pole_id = request.form.get("pole_id", "").strip().upper()
        if pole_id:
            return redirect(url_for("citizen.report_fault", pole_id=pole_id))
        flash("Please enter or scan a Pole ID.", "warning")

    return render_template("qr_scanner/qr_scanner.html", poles=poles)