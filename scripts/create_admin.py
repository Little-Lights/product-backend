import getpass
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from db.models import SessionLocal, User


def main() -> None:
    email = input("Email: ").strip()
    if not email:
        print("Email is required.")
        return
    password = getpass.getpass("Password: ")
    again = getpass.getpass("Password again: ")
    if password != again:
        print("Those passwords did not match.")
        return
    if password == "":
        print("Password is required.")
        return
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == email).first()
        if user is None:
            user = User(email=email)
            user.set_password(password)
            user.is_admin = True  # type: ignore[assignment]
            db.add(user)
        else:
            user.set_password(password)
            user.is_admin = True  # type: ignore[assignment]
        try:
            db.commit()
        except Exception:
            db.rollback()
            print("Could not save the admin.")
            raise
        print("Admin is ready.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
