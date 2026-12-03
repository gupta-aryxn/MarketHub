
import os

from dotenv import load_dotenv
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.models import User
from app.core.auth import hash_password

load_dotenv()

admin_name = os.getenv("ADMIN_NAME")
admin_email = os.getenv("ADMIN_EMAIL")
admin_password = os.getenv("ADMIN_PASSWORD")

if not all([admin_name, admin_email, admin_password]):
    raise RuntimeError(
        "ADMIN_NAME, ADMIN_EMAIL and ADMIN_PASSWORD must be set in .env"
    )

db: Session = SessionLocal()

try:
    admin = db.query(User).filter(User.email == admin_email).first()

    if admin:
        admin.name = admin_name
        admin.hashed_password = hash_password(admin_password)
        admin.role = "ADMIN"
        print("Existing account updated to ADMIN.")
    else:
        admin = User(
            name=admin_name,
            email=admin_email,
            hashed_password=hash_password(admin_password),
            role="ADMIN",
        )
        db.add(admin)
        print("Admin account created.")

    db.commit()

except Exception:
    db.rollback()
    raise

finally:
    db.close()
