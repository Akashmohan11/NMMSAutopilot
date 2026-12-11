"""Routes for the main NMMS Autopilot Flask app (foundation only)."""

from flask import Blueprint, jsonify, render_template

from app import config

bp = Blueprint("main", __name__)


@bp.route("/")
def index():
    """Simple home page with links to health check and mock KSEAB portal."""
    settings = config.load_settings()
    portal_url = settings["portal"]["base_url"]
    return render_template("index.html", portal_url=portal_url)


@bp.route("/health")
def health():
    """Health check endpoint."""
    return jsonify({"status": "ok", "service": "nmms-autopilot"})
