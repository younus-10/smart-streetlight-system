import sqlite3
from pathlib import Path
from werkzeug.security import generate_password_hash
from config import Config


def get_db_connection(db_path=None):
    """Create a SQLite connection with foreign keys enabled and row dict-like access."""
    resolved_path = db_path or Config.DATABASE_PATH
    Path(resolved_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(resolved_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path):
    """Initialize all 6 required tables and seed default user accounts if empty."""
    conn = get_db_connection(db_path)
    cursor = conn.cursor()

    cursor.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('citizen', 'technician', 'admin')),
            phone TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS streetlights (
            pole_id TEXT PRIMARY KEY,
            area TEXT NOT NULL,
            address TEXT NOT NULL,
            latitude REAL NOT NULL,
            longitude REAL NOT NULL,
            qr_code TEXT,
            pole_status TEXT NOT NULL DEFAULT 'Active'
        );

        CREATE TABLE IF NOT EXISTS complaints (
            complaint_id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            pole_id TEXT NOT NULL,
            fault_type TEXT NOT NULL,
            description TEXT NOT NULL,
            photo TEXT,
            status TEXT NOT NULL DEFAULT 'Pending',
            priority TEXT NOT NULL DEFAULT 'Normal',
            report_count INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (user_id) ON DELETE CASCADE,
            FOREIGN KEY (pole_id) REFERENCES streetlights (pole_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS assignments (
            assignment_id INTEGER PRIMARY KEY AUTOINCREMENT,
            complaint_id TEXT NOT NULL,
            technician_id INTEGER NOT NULL,
            assigned_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            repair_notes TEXT,
            before_photo TEXT,
            after_photo TEXT,
            completion_date TIMESTAMP,
            FOREIGN KEY (complaint_id) REFERENCES complaints (complaint_id) ON DELETE CASCADE,
            FOREIGN KEY (technician_id) REFERENCES users (user_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS notifications (
            notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            complaint_id TEXT,
            message TEXT NOT NULL,
            is_read INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (user_id) ON DELETE CASCADE,
            FOREIGN KEY (complaint_id) REFERENCES complaints (complaint_id) ON DELETE SET NULL
        );

        CREATE TABLE IF NOT EXISTS complaint_history (
            history_id INTEGER PRIMARY KEY AUTOINCREMENT,
            complaint_id TEXT NOT NULL,
            old_status TEXT,
            new_status TEXT NOT NULL,
            updated_by INTEGER,
            remarks TEXT,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (complaint_id) REFERENCES complaints (complaint_id) ON DELETE CASCADE,
            FOREIGN KEY (updated_by) REFERENCES users (user_id) ON DELETE SET NULL
        );
        """
    )

    existing_users = cursor.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if existing_users == 0:
        seed_users = [
            (
                "System Admin",
                "admin@streetlight.local",
                generate_password_hash("Admin@123"),
                "admin",
                "9000000001",
            ),
            (
                "Ramesh Tech",
                "tech1@streetlight.local",
                generate_password_hash("Tech@123"),
                "technician",
                "9000000002",
            ),
            (
                "Asha Citizen",
                "citizen@streetlight.local",
                generate_password_hash("Citizen@123"),
                "citizen",
                "9000000003",
            ),
        ]
        cursor.executemany(
            """
            INSERT INTO users (name, email, password_hash, role, phone)
            VALUES (?, ?, ?, ?, ?)
            """,
            seed_users,
        )

    conn.commit()
    conn.close()