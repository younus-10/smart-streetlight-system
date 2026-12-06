import uuid
from datetime import datetime, timezone


def suggest_priority(conn, pole_id, fault_type):
    """Suggest complaint priority based on fault severity, location, and pole fault history."""
    normalized_fault = (fault_type or "").strip().lower()

    if normalized_fault in {"fallen pole", "exposed electrical wires"}:
        return "Critical"

    pole = conn.execute(
        "SELECT area, address FROM streetlights WHERE pole_id = ?",
        (pole_id,),
    ).fetchone()

    location_text = f"{pole['area'] if pole else ''} {pole['address'] if pole else ''}".lower()
    if "main" in location_text or "highway" in location_text or ("road" in location_text and "main" in location_text):
        return "High"

    flicker_count = conn.execute(
        """
        SELECT COALESCE(SUM(report_count), 0)
        FROM complaints
        WHERE pole_id = ? AND LOWER(fault_type) = 'flickering light'
        """,
        (pole_id,),
    ).fetchone()[0]

    if normalized_fault == "flickering light" and flicker_count >= 1:
        return "Medium"

    return "Normal"


def add_notification(conn, user_id, complaint_id, message):
    """Create a notification record for a user."""
    conn.execute(
        """
        INSERT INTO notifications (user_id, complaint_id, message, is_read)
        VALUES (?, ?, ?, 0)
        """,
        (user_id, complaint_id, message),
    )


def add_history_entry(conn, complaint_id, old_status, new_status, updated_by, remarks):
    """Record a status/workflow change in complaint_history."""
    conn.execute(
        """
        INSERT INTO complaint_history (complaint_id, old_status, new_status, updated_by, remarks)
        VALUES (?, ?, ?, ?, ?)
        """,
        (complaint_id, old_status, new_status, updated_by, remarks),
    )


def create_or_group_complaint(conn, user_id, pole_id, fault_type, description, photo=None):
    """
    Group into an existing open complaint for the same pole & fault_type if present,
    otherwise create a new complaint with auto-suggested priority, history, and notification.
    """
    existing = conn.execute(
        """
        SELECT complaint_id, report_count, status
        FROM complaints
        WHERE pole_id = ?
          AND LOWER(fault_type) = LOWER(?)
          AND status IN ('Pending', 'Assigned', 'In Progress')
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (pole_id, fault_type),
    ).fetchone()

    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    if existing:
        new_count = existing["report_count"] + 1
        conn.execute(
            """
            UPDATE complaints
            SET report_count = ?, updated_at = ?
            WHERE complaint_id = ?
            """,
            (new_count, now_str, existing["complaint_id"]),
        )
        add_history_entry(
            conn,
            existing["complaint_id"],
            existing["status"],
            existing["status"],
            user_id,
            f"Duplicate report linked (total reports: {new_count}).",
        )
        add_notification(
            conn,
            user_id,
            existing["complaint_id"],
            f"Your report for pole {pole_id} was linked to existing complaint {existing['complaint_id']} (Reports: {new_count}).",
        )
        return existing["complaint_id"], True

    complaint_id = f"CMP-{uuid.uuid4().hex[:8].upper()}"
    priority = suggest_priority(conn, pole_id, fault_type)

    conn.execute(
        """
        INSERT INTO complaints (
            complaint_id, user_id, pole_id, fault_type, description,
            photo, status, priority, report_count, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, 'Pending', ?, 1, ?, ?)
        """,
        (
            complaint_id,
            user_id,
            pole_id,
            fault_type,
            description,
            photo,
            priority,
            now_str,
            now_str,
        ),
    )

    add_history_entry(
        conn,
        complaint_id,
        None,
        "Pending",
        user_id,
        f"Complaint submitted with priority {priority}.",
    )
    add_notification(
        conn,
        user_id,
        complaint_id,
        f"Complaint {complaint_id} submitted for pole {pole_id} ({priority} priority).",
    )

    return complaint_id, False


def calculate_ageing_hours(created_at_str):
    """Return elapsed hours since complaint creation."""
    if not created_at_str:
        return 0.0
    try:
        created_dt = datetime.strptime(str(created_at_str)[:19], "%Y-%m-%d %H:%M:%S")
        now_dt = datetime.now(timezone.utc).replace(tzinfo=None)
        delta_hours = (now_dt - created_dt).total_seconds() / 3600.0
        return round(max(delta_hours, 0.0), 1)
    except ValueError:
        return 0.0


def is_complaint_overdue(created_at_str, priority, status):
    """Flag open complaints as overdue based on priority threshold."""
    if (status or "").lower() in {"resolved", "closed", "rejected"}:
        return False
    age_hours = calculate_ageing_hours(created_at_str)
    threshold = 24.0 if (priority or "").lower() == "critical" else 48.0
    return age_hours >= threshold


def update_repair_progress(
    conn,
    complaint_id,
    technician_id,
    new_status,
    repair_notes="",
    before_photo=None,
    after_photo=None,
):
    """
    Update assignment repair details/photos, complaint status, history log,
    and notify the citizen who reported the complaint.
    """
    complaint = conn.execute(
        "SELECT status, user_id, pole_id FROM complaints WHERE complaint_id = ?",
        (complaint_id,),
    ).fetchone()
    if not complaint:
        raise ValueError(f"Complaint {complaint_id} not found")

    old_status = complaint["status"]
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    assignment = conn.execute(
        """
        SELECT assignment_id, before_photo, after_photo
        FROM assignments
        WHERE complaint_id = ? AND technician_id = ?
        ORDER BY assignment_id DESC
        LIMIT 1
        """,
        (complaint_id, technician_id),
    ).fetchone()

    final_before = before_photo or (assignment["before_photo"] if assignment else None)
    final_after = after_photo or (assignment["after_photo"] if assignment else None)
    completion_date = now_str if new_status in {"Resolved", "Completed"} else None

    if assignment:
        conn.execute(
            """
            UPDATE assignments
            SET repair_notes = ?,
                before_photo = ?,
                after_photo = ?,
                completion_date = COALESCE(?, completion_date)
            WHERE assignment_id = ?
            """,
            (repair_notes, final_before, final_after, completion_date, assignment["assignment_id"]),
        )
    else:
        conn.execute(
            """
            INSERT INTO assignments (
                complaint_id, technician_id, repair_notes,
                before_photo, after_photo, completion_date
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (complaint_id, technician_id, repair_notes, final_before, final_after, completion_date),
        )

    conn.execute(
        """
        UPDATE complaints
        SET status = ?, updated_at = ?
        WHERE complaint_id = ?
        """,
        (new_status, now_str, complaint_id),
    )

    if new_status in {"Resolved", "Closed"}:
        conn.execute(
            "UPDATE streetlights SET pole_status = 'Active' WHERE pole_id = ?",
            (complaint["pole_id"],),
        )

    remarks = repair_notes.strip() if repair_notes else f"Status updated to {new_status}."
    add_history_entry(conn, complaint_id, old_status, new_status, technician_id, remarks)
    add_notification(
        conn,
        complaint["user_id"],
        complaint_id,
        f"Complaint {complaint_id} ({complaint['pole_id']}) updated from {old_status} to {new_status}.",
    )