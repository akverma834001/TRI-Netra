"""Provision an account for the optional authenticated local research API."""
import argparse
import getpass
from .auth import DEMO_USERS, hash_password
from .config import settings
from .database import User, SessionLocal, init_db

ROLES = ("phc_operator", "ophthalmologist", "district_admin", "ml_admin", "sysadmin")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username")
    parser.add_argument("role", choices=ROLES)
    parser.add_argument("--name", required=True)
    args = parser.parse_args()
    if not settings.AUTH_REQUIRED:
        parser.error("Enable TRINETRA_REQUIRE_AUTH=1 outside public-demo mode first")
    if args.username in {entry["username"] for entry in DEMO_USERS} or not args.username.strip():
        parser.error("Choose a non-demo username")
    password = getpass.getpass("New password (at least 12 characters): ")
    if len(password) < 12 or password != getpass.getpass("Repeat password: "):
        parser.error("Password too short or confirmation mismatch")
    init_db()
    with SessionLocal() as db:
        if db.query(User).filter(User.username == args.username).first():
            parser.error("Account already exists")
        db.add(User(username=args.username, full_name=args.name, role=args.role, password_hash=hash_password(password)))
        db.commit()
    print("Research account created.")


if __name__ == "__main__":
    main()
