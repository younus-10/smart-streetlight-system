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


def _table_columns(conn, table_name):
    return [col[1] for col in conn.execute(f"PRAGMA table_info({table_name})").fetchall()]


def _pick_col(cols, *candidates):
    for name in candidates:
        if name in cols:
            return name
    return None


def _qr_folder():
    default_qr_dir = os.path.join(current_app.static_folder, "qrcodes")
    configured = current_app.config.get("QR_FOLDER")
    if configured:
        norm_cfg = os.path.normpath(configured)
        norm_static = os.path.normpath(current_app.static_folder)
        if norm_cfg == norm_static:
            os.makedirs(default_qr_dir, exist_ok=True)
            return default_qr_dir
        os.makedirs(configured, exist_ok=True)
        return configured
    os.makedirs(default_qr_dir, exist_ok=True)
    return default_qr_dir


def _static_rel_for_qr(pole_id):
    """Return a valid static-relative path such as 'qrcodes/SL-001.png'."""
    folder = _qr_folder()
    abs_file = os.path.join(folder, f"{pole_id}.png")
    try:
        rel = os.path.relpath(abs_file, current_app.static_folder).replace("\\", "/")
        if not rel.startswith("..") and "/" in rel:
            return rel
    except ValueError:
        pass
    fallback_dir = os.path.join(current_app.static_folder, "qrcodes")
    os.makedirs(fallback_dir, exist_ok=True)
    return f"qrcodes/{pole_id}.png"


def _normalize_qr_path(raw_val, pole_id):
    cleaned = (raw_val or "").strip().replace("\\", "/")
    if cleaned.startswith("static/"):
        cleaned = cleaned[len("static/"):]
    if not cleaned:
        return _static_rel_for_qr(pole_id)
    if "/" not in cleaned:
        cleaned = f"qrcodes/{cleaned}"
    return cleaned


def _generate_qr_image(pole_id):
    """Create a QR PNG pointing to the fault report form pre-filled with pole_id."""
    report_url = url_for("citizen.report_fault", pole_id=pole_id, _external=True)
    rel_path = _static_rel_for_qr(pole_id)
    full_path = os.path.join(current_app.static_folder, rel_path.replace("/", os.sep))
    os.makedirs(os.path.dirname(full_path), exist_ok=True)

    img = qrcode.make(report_url)
    img.save(full_path)
    return rel_path


def _serialize_poles(conn):
    cols = _table_columns(conn, "streetlights")
    area_col = _pick_col(cols, "area", "area_name", "location")
    addr_col = _pick_col(cols, "address", "landmark")
    status_col = _pick_col(cols, "pole_status", "status")
    qr_col = _pick_col(cols, "qr_path", "qr_code", "qr_image", "qr_file")
    pk_col = _pick_col(cols, "id", "pole_id")
    order_col = "pole_id" if "pole_id" in cols else "rowid"

    rows = conn.execute(f"SELECT * FROM streetlights ORDER BY {order_col} ASC").fetchall()
    result = []
    for r in rows:
        d = dict(r)
        pole_id = str(d.get("pole_id") or "")
        raw_qr = str(d.get(qr_col) or "") if qr_col else ""
        qr_val = _normalize_qr_path(raw_qr, pole_id)
        d["id"] = d.get(pk_col) if pk_col else pole_id
        d["area_name"] = d.get(area_col) or "" if area_col else ""
        d["landmark"] = d.get(addr_col) or "" if addr_col else ""
        d["status"] = d.get(status_col) or "Working" if status_col else "Working"
        d["qr_path"] = qr_val
        d["_qr_col"] = qr_col
        d["_pk_col"] = pk_col
        result.append(d)
    return result, cols, area_col, addr_col, status_col, qr_col, pk_col


@poles_qr_bp.route("/poles", methods=["GET", "POST"])
@role_required("Admin")
def manage_poles():
    conn = get_db_connection()
    _, cols, area_col, addr_col, status_col, qr_col, pk_col = _serialize_poles(conn)

    if request.method == "POST":
        pole_id = request.form.get("pole_id", "").strip().upper()
        area_name = (
            request.form.get("area_name")
            or request.form.get("area")
            or ""
        ).strip()
        landmark = (
            request.form.get("landmark")
            or request.form.get("address")
            or ""
        ).strip()
        lat_raw = request.form.get("latitude", "").strip()
        lon_raw = request.form.get("longitude", "").strip()

        if not pole_id or not area_name or not lat_raw or not lon_raw:
            flash("Pole ID, Area Name, Latitude, and Longitude are required.", "warning")
        else:
            try:
                lat = float(lat_raw)
                lon = float(lon_raw)
                qr_rel = _generate_qr_image(pole_id)

                insert_cols = ["pole_id"]
                insert_vals = [pole_id]

                if area_col:
                    insert_cols.append(area_col)
                    insert_vals.append(area_name)
                if addr_col:
                    insert_cols.append(addr_col)
                    insert_vals.append(landmark)
                if "latitude" in cols:
                    insert_cols.append("latitude")
                    insert_vals.append(lat)
                if "longitude" in cols:
                    insert_cols.append("longitude")
                    insert_vals.append(lon)
                if qr_col:
                    insert_cols.append(qr_col)
                    insert_vals.append(qr_rel)
                if status_col:
                    insert_cols.append(status_col)
                    insert_vals.append("Working")

                placeholders = ", ".join(["?"] * len(insert_cols))
                conn.execute(
                    f"INSERT INTO streetlights ({', '.join(insert_cols)}) VALUES ({placeholders})",
                    insert_vals,
                )
                conn.commit()
                flash(f"Pole {pole_id} added and QR code generated!", "success")
            except ValueError:
                flash("Latitude and Longitude must be valid numbers.", "danger")
            except Exception as exc:
                flash(f"Could not add pole (maybe {pole_id} already exists): {exc}", "danger")

    poles, _, _, _, _, qr_col, pk_col = _serialize_poles(conn)

    updated = False
    for p in poles:
        expected_rel = _static_rel_for_qr(p["pole_id"])
        expected_abs = os.path.join(current_app.static_folder, expected_rel.replace("/", os.sep))
        if not os.path.exists(expected_abs):
            expected_rel = _generate_qr_image(p["pole_id"])
        if p["qr_path"] != expected_rel:
            if qr_col and pk_col:
                conn.execute(
                    f"UPDATE streetlights SET {qr_col} = ? WHERE {pk_col} = ?",
                    (expected_rel, p[pk_col]),
                )
                updated = True
            p["qr_path"] = expected_rel

    if updated:
        conn.commit()
        poles, _, _, _, _, _, _ = _serialize_poles(conn)

    conn.close()
    return render_template("poles_qr/streetlights.html", poles=poles)


@poles_qr_bp.route("/qr-codes")
@role_required("Admin")
def qr_codes():
    conn = get_db_connection()
    poles, _, _, _, _, qr_col, pk_col = _serialize_poles(conn)

    updated = False
    for p in poles:
        expected_rel = _static_rel_for_qr(p["pole_id"])
        expected_abs = os.path.join(current_app.static_folder, expected_rel.replace("/", os.sep))
        if not os.path.exists(expected_abs):
            expected_rel = _generate_qr_image(p["pole_id"])
        if p["qr_path"] != expected_rel:
            if qr_col and pk_col:
                conn.execute(
                    f"UPDATE streetlights SET {qr_col} = ? WHERE {pk_col} = ?",
                    (expected_rel, p[pk_col]),
                )
                updated = True
            p["qr_path"] = expected_rel

    if updated:
        conn.commit()
        poles, _, _, _, _, _, _ = _serialize_poles(conn)

    conn.close()
    return render_template("poles_qr/qr_codes.html", poles=poles)


@poles_qr_bp.route("/scan", methods=["GET", "POST"])
@login_required
def qr_scanner():
    conn = get_db_connection()
    poles, _, _, _, _, _, _ = _serialize_poles(conn)
    conn.close()

    if request.method == "POST":
        pole_id = request.form.get("pole_id", "").strip().upper()
        if pole_id:
            return redirect(url_for("citizen.report_fault", pole_id=pole_id))
        flash("Please enter or scan a Pole ID.", "warning")

    return render_template("qr_scanner/qr_scanner.html", poles=poles)