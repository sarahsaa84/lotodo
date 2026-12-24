"""Start Lotodo.

    python run.py                      # http://127.0.0.1:8000
    python run.py --port 8080
    python run.py --db data/other.db
"""

import argparse
import os

from app.server import create_server

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB = os.path.join(BASE_DIR, "data", "todo.db")


def main():
    parser = argparse.ArgumentParser(description="Lotodo")
    parser.add_argument("--host", default=os.environ.get("TODO_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("TODO_PORT", "8000")))
    parser.add_argument("--db", default=os.environ.get("TODO_DB_PATH", DEFAULT_DB))
    args = parser.parse_args()

    server = create_server(args.db, args.host, args.port)
    print(f"Lotodo running at http://{args.host}:{args.port}")
    print(f"Database: {os.path.abspath(args.db)}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
