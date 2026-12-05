"""Authentication (FR-PLT-01). Successful and failed logins are audited (FR-PLT-05)."""

from sqlalchemy.orm import Session

from app.config import Settings
from app.errors import NotAuthenticated
from app.platform.audit import service as audit
from app.platform.security import create_access_token, verify_password
from app.platform.users import repository as users
from app.platform.users.models import User

INVALID_CREDENTIALS = "Incorrect email or password"


def authenticate(db: Session, email: str, password: str, ip_address: str | None = None) -> User:
    user = users.get_by_email(db, email)
    if user is None or not user.is_active or not verify_password(password, user.password_hash):
        # The same message for every failure, so an attacker cannot tell which part was wrong.
        reason = "unknown email" if user is None else "inactive account" if not user.is_active else "wrong password"
        audit.record(db, "auth.login_failed", None, "user", user.id if user else None, reason,
                     ip_address, actor_email=email)
        db.commit()
        raise NotAuthenticated(INVALID_CREDENTIALS)

    audit.record(db, "auth.login", user, "user", user.id, ip_address=ip_address)
    db.commit()
    return user


def issue_token(settings: Settings, user: User) -> str:
    return create_access_token(user.id, settings.security.secret_key, settings.app.token_expire_minutes)


def logout(db: Session, user: User | None, ip_address: str | None = None) -> None:
    if user is not None:
        audit.record(db, "auth.logout", user, "user", user.id, ip_address=ip_address)
        db.commit()
