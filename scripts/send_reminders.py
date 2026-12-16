"""Send due reminders once, then exit. Run it every 5 minutes from a scheduler.

    python scripts/send_reminders.py

It uses DATABASE_URL from .env like the app. Safe to run as often as you like:
a reminder is never sent twice.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from db.models import SessionLocal  # noqa: E402
from utils.reminders import run_reminders  # noqa: E402


def main() -> int:
    db = SessionLocal()
    try:
        print(json.dumps(run_reminders(db)))
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
