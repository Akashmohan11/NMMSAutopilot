"""Start the main NMMS Autopilot Flask app on port 5000."""

from app import create_app, db


def main() -> None:
    db.init_db()
    app = create_app()
    app.run(host="127.0.0.1", port=5000, debug=True)


if __name__ == "__main__":
    main()
