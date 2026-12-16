"""Permanently delete accounts whose 30 days are over, then exit. Run it once a day.

    python scripts/delete_accounts.py

It uses DATABASE_URL from .env like the app. Safe to run as often as you like: an account
is only deleted once its delete_after date has passed, and a deleted account is gone.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from db.models import SessionLocal  # noqa: E402
from utils.account_data import purge_due  # noqa: E402


def main() -> int:
    db = SessionLocal()
    try:
        summary = purge_due(db)
        print(json.dumps(summary))
        return 1 if summary["failed"] else 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
