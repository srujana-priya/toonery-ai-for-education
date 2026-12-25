from getpass import getpass
from datetime import datetime, timezone

from backend.database.database import get_db_session
from backend.database.repositories import get_student_by_email
from backend.services.auth_service import hash_password

email = input("Registered WH email: ").strip()
password = getpass("New password: ")
confirmation = getpass("Confirm new password: ")

if password != confirmation:
    print("ERROR: Passwords do not match.")
    raise SystemExit(1)

if len(password) < 8:
    print("ERROR: Password must contain at least 8 characters.")
    raise SystemExit(1)

db = get_db_session()

try:
    student = get_student_by_email(db, email)

    if student is None:
        print("ERROR: Account not found.")
        raise SystemExit(1)

    if not student.is_active:
        print("ERROR: Account is inactive.")
        raise SystemExit(1)

    student.password_hash = hash_password(password)
    student.updated_at = datetime.now(timezone.utc)

    db.commit()

    print("SUCCESS: Password reset for existing student:", student.student_id)

except Exception:
    db.rollback()
    raise

finally:
    db.close()