import csv
import io
from datetime import datetime
from services.complaint_service import calculate_ageing_hours, is_complaint_overdue


def get_analytics_summary(conn):
    """Aggregate core metrics, category/area breakdowns, and overdue/ageing stats."""
    total_poles = conn.execute("SELECT COUNT(*) FROM streetlights").fetchone()[0]
    total_citizens = conn.execute(
        "SELECT COUNT(*) FROM users WHERE role = 'citizen'"
    ).fetchone()[0]
    total_technicians = conn.execute(
        "SELECT COUNT(*) FROM users WHERE role = 'technician'"
    ).fetchone()[0]

    complaints = conn.execute(
        """
        SELECT c.*, s.area, s.address
        FROM complaints c
        LEFT JOIN streetlights s ON c.pole_id = s.pole_id
        ORDER BY c.created_at DESC
        """
    ).fetchall()

    status_counts = {
        "Pending": 0,
        "Assigned": 0,
        "In Progress": 0,
        "Resolved": 0,
        "Closed": 0,
        "Rejected": 0,
    }
    priority_counts = {"Critical": 0, "High": 0, "Medium": 0, "Normal": 0}
    fault_counts = {}
    area_counts = {}
    overdue_count = 0

    for row in complaints:
        st = row["status"] or "Pending"
        status_counts[st] = status_counts.get(st, 0) + 1

        pr = row["priority"] or "Normal"
        priority_counts[pr] = priority_counts.get(pr, 0) + 1

        ft = row["fault_type"] or "Other"
        fault_counts[ft] = fault_counts.get(ft, 0) + 1

        ar = row["area"] or "Unassigned Area"
        area_counts[ar] = area_counts.get(ar, 0) + 1

        if is_complaint_overdue(row["created_at"], pr, st):
            overdue_count += 1

    resolved_rows = conn.execute(
        """
        SELECT assigned_date, completion_date
        FROM assignments
        WHERE completion_date IS NOT NULL AND assigned_date IS NOT NULL
        """
    ).fetchall()

    durations = []
    for r in resolved_rows:
        try:
            start_dt = datetime.strptime(str(r["assigned_date"])[:19], "%Y-%m-%d %H:%M:%S")
            end_dt = datetime.strptime(str(r["completion_date"])[:19], "%Y-%m-%d %H:%M:%S")
            diff_hrs = (end_dt - start_dt).total_seconds() / 3600.0
            if diff_hrs >= 0:
                durations.append(diff_hrs)
        except ValueError:
            continue

    avg_resolution_hours = round(sum(durations) / len(durations), 1) if durations else 0.0

    open_ages = [
        calculate_ageing_hours(c["created_at"])
        for c in complaints
        if (c["status"] or "").lower() not in {"resolved", "closed", "rejected"}
    ]
    avg_ageing_hours = round(sum(open_ages) / len(open_ages), 1) if open_ages else 0.0

    return {
        "total_poles": total_poles,
        "total_citizens": total_citizens,
        "total_technicians": total_technicians,
        "total_complaints": len(complaints),
        "pending_complaints": status_counts.get("Pending", 0),
        "assigned_complaints": status_counts.get("Assigned", 0),
        "in_progress_complaints": status_counts.get("In Progress", 0),
        "resolved_complaints": status_counts.get("Resolved", 0) + status_counts.get("Closed", 0),
        "critical_complaints": priority_counts.get("Critical", 0),
        "overdue_complaints": overdue_count,
        "avg_resolution_hours": avg_resolution_hours,
        "avg_ageing_hours": avg_ageing_hours,
        "status_counts": status_counts,
        "priority_counts": priority_counts,
        "fault_counts": fault_counts,
        "area_counts": area_counts,
    }


def generate_complaints_csv(conn):
    """Return a CSV string of all complaints (compatible with Excel & spreadsheet tools)."""
    rows = conn.execute(
        """
        SELECT c.complaint_id, c.pole_id, s.area, c.fault_type, c.priority,
               c.status, c.report_count, c.description, c.created_at, c.updated_at
        FROM complaints c
        LEFT JOIN streetlights s ON c.pole_id = s.pole_id
        ORDER BY c.created_at DESC
        """
    ).fetchall()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "Complaint ID",
            "Pole ID",
            "Area",
            "Fault Type",
            "Priority",
            "Status",
            "Report Count",
            "Description",
            "Created At",
            "Updated At",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                r["complaint_id"],
                r["pole_id"],
                r["area"] or "",
                r["fault_type"],
                r["priority"],
                r["status"],
                r["report_count"],
                r["description"],
                r["created_at"],
                r["updated_at"],
            ]
        )
    return output.getvalue()


def generate_summary_pdf_bytes(summary):
    """Build a valid single-page PDF byte stream summarizing system analytics."""
    lines = [
        "Smart Street Light Maintenance System - Analytics Report",
        f"Total Streetlights: {summary['total_poles']} | Total Complaints: {summary['total_complaints']}",
        f"Pending: {summary['pending_complaints']} | Assigned: {summary['assigned_complaints']} | In Progress: {summary['in_progress_complaints']} | Resolved: {summary['resolved_complaints']}",
        f"Critical: {summary['critical_complaints']} | Overdue: {summary['overdue_complaints']} | Avg Repair Time: {summary['avg_resolution_hours']} hrs",
        f"Registered Citizens: {summary['total_citizens']} | Technicians: {summary['total_technicians']}",
    ]

    def escape_pdf_text(text):
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    text_ops = ["BT", "/F1 12 Tf", "50 740 Td", "18 TL"]
    for idx, line in enumerate(lines):
        escaped = escape_pdf_text(line)
        if idx == 0:
            text_ops.append(f"({escaped}) Tj")
        else:
            text_ops.append(f"T* ({escaped}) Tj")
    text_ops.append("ET")
    content_stream = "\n".join(text_ops).encode("latin-1", errors="replace")

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        f"5 0 obj\n<< /Length {len(content_stream)} >>\nstream\n".encode("ascii")
        + content_stream
        + b"\nendstream\nendobj\n",
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj)

    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("ascii"))

    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(pdf)