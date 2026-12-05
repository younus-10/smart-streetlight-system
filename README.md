# Smart Street Light Fault Reporting and Maintenance Management System

A modular Flask and SQLite web application for reporting streetlight faults via QR code or Pole ID, capturing GPS coordinates with Leaflet.js maps, grouping duplicate open complaints per pole, assigning technicians, and verifying completed repairs.

## Tech Stack
- **Backend:** Python, Flask, Werkzeug
- **Database:** SQLite (`sqlite3`) with 4 relational tables (`users`, `streetlights`, `complaints`, `assignments`)
- **Frontend:** HTML5, CSS3, Bootstrap 5, Leaflet.js (OpenStreetMap)
- **QR & Media:** `qrcode`, `Pillow`

## Project Structure
- `app.py` — Application factory, configuration loading, database initialization, and blueprint registration
- `config.py` — Secret key, SQLite path, upload folders, and allowed file extensions
- `database.py` — Schema creation and starter seed data for users, poles, complaints, and assignments
- `auth.py` — Password hashing/verification, session helpers, and role-based access (`role_required`)
- `routes/` — Modular Flask blueprints (`public_routes.py`, `citizen_routes.py`, `poles_qr_routes.py`, `admin_routes.py`, `technician_routes.py`)
- `templates/` — Role-based Jinja2 templates (`base.html`, public pages, dashboards, fault reporting, QR views, tracking, repair updates)
- `static/` — Generated QR PNGs (`static/qrcodes/`), uploaded photos (`static/uploads/`), and custom stylesheet (`static/css/style.css`)

## Running Locally
1. Activate your virtual environment in PowerShell:
   ```powershell
   .\venv\Scripts\Activate.ps1