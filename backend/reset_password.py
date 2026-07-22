"""
Usage: python -m backend.reset_password <username> <new_password>
Creates the user if it doesn't exist, otherwise resets the password.
"""
import sys
import os

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database.db import init_db, get_session
from database.models import User
from backend.security import hash_password


def main():
    if len(sys.argv) != 3:
        print("Usage: python -m backend.reset_password <username> <new_password>")
        sys.exit(1)

    username, new_password = sys.argv[1], sys.argv[2]
    init_db()
    with get_session() as session:
        user = session.query(User).filter_by(username=username).first()
        if user:
            user.password_hash = hash_password(new_password)
            print(f"Password updated for user '{username}'.")
        else:
            session.add(User(username=username, password_hash=hash_password(new_password), is_owner=True))
            print(f"Created new owner user '{username}'.")


if __name__ == "__main__":
    main()
