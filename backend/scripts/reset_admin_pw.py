"""Script to reset admin password.

Usage:
    cd backend && uv run python scripts/reset_admin_pw.py
    # Or with custom email/password:
    cd backend && uv run python scripts/reset_admin_pw.py --email admin@vdw.com --password Admin@123456
"""

import argparse
import sys
from pathlib import Path

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core.auth import get_password_hash
from app.core.database import SessionLocal
from app.core.config import settings
from app.models import User


def reset_password(email: str, password: str):
    """Reset password for a user.

    Args:
        email: User email
        password: New password (plain text)

    Returns:
        True if successful, False if user not found
    """
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == email).first()
        if not user:
            print(f"ERROR: User {email} not found in database.")
            return False

        new_hash = get_password_hash(password)
        user.hashed_password = new_hash
        user.token_version += 1  # Invalidate existing tokens
        db.commit()
        print(f"SUCCESS: Password for {user.email} has been reset to: {password}")
        print(f"Token version incremented to {user.token_version} (existing tokens invalidated).")
        return True
    except Exception as e:
        print(f"ERROR: Failed to reset password: {e}")
        db.rollback()
        return False
    finally:
        db.close()


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(description="Reset admin password")
    parser.add_argument(
        "--email",
        type=str,
        default="admin@vdw.com",
        help="Admin email (default: admin@vdw.com)",
    )
    parser.add_argument(
        "--password",
        type=str,
        default="Admin@123456",
        help="New password (default: Admin@123456)",
    )

    args = parser.parse_args()

    reset_password(args.email, args.password)


if __name__ == "__main__":
    main()
