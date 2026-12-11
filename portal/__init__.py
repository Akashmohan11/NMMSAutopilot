"""Mock KSEAB NMMS Portal Flask application factory (port 5001)."""

from pathlib import Path
from flask import Flask

from app import config


def create_portal_app(portal_db_path: Path | None = None) -> Flask:
    """Create and configure the Mock KSEAB Portal Flask app."""
    portal_app = Flask(
        __name__,
        template_folder="templates",
    )
    portal_app.secret_key = "mock-kseab-demo-secret-key-not-for-production"
    portal_app.config["PORTAL_DB_PATH"] = (
        Path(portal_db_path) if portal_db_path else config.PORTAL_DB_PATH
    )

    from portal.db import init_portal_db
    from portal.routes import portal_bp

    init_portal_db(portal_app.config["PORTAL_DB_PATH"])
    portal_app.register_blueprint(portal_bp)
    return portal_app
