from flask import Flask
from auth import get_current_user
from config import Config
from database import init_db
from routes.admin_routes import admin_bp
from routes.citizen_routes import citizen_bp
from routes.poles_qr_routes import poles_qr_bp
from routes.public_routes import public_bp
from routes.technician_routes import technician_bp


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    # Create SQLite tables and insert starter demo rows if empty
    init_db(app.config.get("DATABASE_PATH", Config.DATABASE_PATH))

    # Register route blueprints
    app.register_blueprint(public_bp)
    app.register_blueprint(citizen_bp)
    app.register_blueprint(poles_qr_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(technician_bp)

    # Expose current_user to all HTML templates automatically
    @app.context_processor
    def inject_user():
        return {"current_user": get_current_user()}

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True)