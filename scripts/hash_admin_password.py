"""Print a bcrypt hash for ADMIN_PASSWORD_HASH.

Run: python scripts/hash_admin_password.py
It asks for the password (hidden) and prints only the hash, which goes in .env.
"""
import getpass
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from db.models import pwd_context  # noqa: E402


def main() -> None:
    password = getpass.getpass("Admin password: ")
    again = getpass.getpass("Admin password again: ")
    if not password or password != again:
        print("The passwords are empty or do not match.")
        return
    if len(password) < 12:
        print("Use at least 12 characters.")
        return
    print("ADMIN_PASSWORD_HASH=" + pwd_context.hash(password))


if __name__ == "__main__":
    main()
