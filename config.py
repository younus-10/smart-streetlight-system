import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")
STATIC_DIR = os.path.join(BASE_DIR, "static")

# Ensure required runtime directories exist before Flask or SQLite uses them
os.makedirs(INSTANCE_DIR, exist_ok=True)
os.makedirs(os.path.join(STATIC_DIR, "qrcodes"), exist_ok=True)
os.makedirs(os.path.join(STATIC_DIR, "uploads", "faults"), exist_ok=True)
os.makedirs(os.path.join(STATIC_DIR, "uploads", "repairs"), exist_ok=True)


class Config:
    SECRET_KEY = "vtu-streetlight-secret-key-change-in-prod"
    DATABASE_PATH = os.path.join(INSTANCE_DIR, "streetlight.db")
    QR_FOLDER = os.path.join(STATIC_DIR, "qrcodes")
    FAULT_UPLOAD_FOLDER = os.path.join(STATIC_DIR, "uploads", "faults")
    REPAIR_UPLOAD_FOLDER = os.path.join(STATIC_DIR, "uploads", "repairs")
    ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}