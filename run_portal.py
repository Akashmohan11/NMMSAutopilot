"""Start the Mock KSEAB NMMS Portal Flask app on port 5001."""

from portal import create_portal_app


def main() -> None:
    portal_app = create_portal_app()
    portal_app.run(host="127.0.0.1", port=5001, debug=True)


if __name__ == "__main__":
    main()
