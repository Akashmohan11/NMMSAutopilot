"""Main Flask application factory for NMMS Autopilot (port 5000)."""

from pathlib import Path
from flask import Flask

from app import config


def create_app(db_path: Path | None = None) -> Flask:
    """Create and configure the NMMS Autopilot Flask app."""
    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
    )
    app.config["DB_PATH"] = Path(db_path) if db_path else config.DB_PATH

    from app.routes import bp

    app.register_blueprint(bp)
    return app
