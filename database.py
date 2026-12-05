import sqlite3
from werkzeug.security import generate_password_hash
from config import Config


def get_db_connection():
    conn = sqlite3.connect(Config.DATABASE_PATH)
    # Return rows as dictionary-like objects so columns can be read by name
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('Citizen', 'Admin', 'Technician')),
            phone TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS streetlights (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pole_id TEXT UNIQUE NOT NULL,
            area_name TEXT NOT NULL,
            landmark TEXT,
            latitude REAL NOT NULL,
            longitude REAL NOT NULL,
            qr_path TEXT,
            status TEXT NOT NULL DEFAULT 'Active',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS complaints (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_code TEXT UNIQUE NOT NULL,
            pole_id TEXT NOT NULL,
            citizen_id INTEGER NOT NULL,
            fault_type TEXT NOT NULL,
            description TEXT,
            fault_photo TEXT,
            latitude REAL,
            longitude REAL,
            status TEXT NOT NULL DEFAULT 'Pending',
            priority TEXT NOT NULL DEFAULT 'Normal',
            report_count INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (pole_id) REFERENCES streetlights(pole_id),
            FOREIGN KEY (citizen_id) REFERENCES users(id)
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS assignments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            complaint_id INTEGER UNIQUE NOT NULL,
            technician_id INTEGER NOT NULL,
            assigned_by INTEGER NOT NULL,
            repair_notes TEXT,
            repair_photo TEXT,
            assigned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            completed_at TIMESTAMP,
            FOREIGN KEY (complaint_id) REFERENCES complaints(id),
            FOREIGN KEY (technician_id) REFERENCES users(id),
            FOREIGN KEY (assigned_by) REFERENCES users(id)
        )
    """)

    # Seed demo accounts only if no users exist yet
    if cur.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        users = [
            ("Ward Admin", "admin@streetlight.local", generate_password_hash("Admin@123"), "Admin", "9000000001"),
            ("Ramesh Tech", "tech1@streetlight.local", generate_password_hash("Tech@123"), "Technician", "9000000002"),
            ("Suresh Tech", "tech2@streetlight.local", generate_password_hash("Tech@123"), "Technician", "9000000003"),
            ("Asha Citizen", "citizen@streetlight.local", generate_password_hash("Citizen@123"), "Citizen", "9000000004"),
        ]
        cur.executemany(
            "INSERT INTO users (name, email, password_hash, role, phone) VALUES (?, ?, ?, ?, ?)",
            users,
        )

    # Seed sample poles only if streetlights table is empty
    if cur.execute("SELECT COUNT(*) FROM streetlights").fetchone()[0] == 0:
        poles = [
            ("SL-001", "Main Market Road", "Near Bus Stop", 12.9716, 77.5946, None, "Active"),
            ("SL-002", "College Campus Gate", "Opposite Library", 12.9724, 77.5955, None, "Active"),
            ("SL-003", "Park Avenue", "Children Play Area", 12.9731, 77.5938, None, "Faulty"),
            ("SL-004", "Station Junction", "Under Flyover", 12.9709, 77.5961, None, "Active"),
        ]
        cur.executemany(
            """INSERT INTO streetlights (pole_id, area_name, landmark, latitude, longitude, qr_path, status)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            poles,
        )

    # Seed one sample complaint on SL-003 if complaints table is empty
    if cur.execute("SELECT COUNT(*) FROM complaints").fetchone()[0] == 0:
        citizen_row = cur.execute("SELECT id FROM users WHERE email = ?", ("citizen@streetlight.local",)).fetchone()
        if citizen_row:
            cur.execute(
                """INSERT INTO complaints
                   (ticket_code, pole_id, citizen_id, fault_type, description, latitude, longitude, status, priority, report_count)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    "CMP-1001",
                    "SL-003",
                    citizen_row["id"],
                    "Light Off",
                    "Streetlight near play area stays dark after sunset.",
                    12.9731,
                    77.5938,
                    "Pending",
                    "High",
                    1,
                ),
            )

    conn.commit()
    conn.close()