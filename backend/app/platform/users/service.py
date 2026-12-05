"""User account management (FR-PLT-03, FR-PLT-04).

Every change is written to the audit log in the same transaction (FR-PLT-05) and
published as an event, so other parts of the system can react (AD-4).
"""

import logging
import secrets

from sqlalchemy.orm import Session

from app.config import Settings
from app.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.pagination import PageParams
from app.platform.audit import service as audit
from app.platform.events import bus
from app.platform.roles import Role
from app.platform.security import hash_password, verify_password
from app.platform.users import repository
from app.platform.users.models import User

log = logging.getLogger(__name__)


def get(db: Session, user_id: int) -> User:
    user = repository.get(db, user_id)
    if user is None:
        raise NotFound("User not found")
    return user


def search(db: Session, params: PageParams, query: str | None = None, role: str | None = None):
    return repository.search(db, params, query, role)


def active_ids_with_role(db: Session, role: str) -> list[int]:
    """Active users with a role, e.g. everyone in HR to notify about a new request."""
    return repository.active_ids_with_role(db, role)


def _new_user(db: Session, settings: Settings, email: str, full_name: str, password: str, roles) -> User:
    if repository.get_by_email(db, email):
        raise Conflict("A user with this email already exists")
    user = User(
        email=email,
        full_name=full_name.strip(),
        password_hash=hash_password(password, settings.security.bcrypt_rounds),
        is_active=True,
    )
    user.set_roles([str(r) for r in roles])
    return repository.add(db, user)


def create_user(db: Session, settings: Settings, actor: User, email, full_name, password, roles) -> User:
    user = _new_user(db, settings, email, full_name, password, roles)
    audit.record(db, "user.created", actor, "user", user.id, f"{user.email} with roles {', '.join(user.role_names)}")
    bus.publish("user.created", db=db, user=user)
    db.commit()
    return user


def provision_employee_account(db: Session, settings: Settings, actor: User, email: str, full_name: str):
    """Give a new employee a sign-in account, inside the caller's transaction.

    An existing account with the same email (for example a hired candidate) is reused
    and gets the ``employee`` role. Returns ``(user, temporary_password)``; the password
    is ``None`` when an existing account was reused.
    """
    user = repository.get_by_email(db, email)
    if user is not None:
        if not user.is_active:
            raise Conflict("The account with this email is deactivated; reactivate it first")
        if Role.EMPLOYEE not in user.role_names:
            user.set_roles([*user.role_names, Role.EMPLOYEE])
            audit.record(db, "user.updated", actor, "user", user.id, "employee role added on hiring")
        return user, None

    password = secrets.token_urlsafe(9)
    user = _new_user(db, settings, email, full_name, password, [Role.EMPLOYEE])
    audit.record(db, "user.created", actor, "user", user.id, f"{user.email} with roles employee (hiring)")
    bus.publish("user.created", db=db, user=user)
    return user, password


def deactivate_account(db: Session, actor: User | None, user_id: int, reason: str) -> None:
    """Block sign-in, inside the caller's transaction (used when an employee leaves)."""
    user = repository.get(db, user_id)
    if user is not None and user.is_active:
        user.is_active = False
        audit.record(db, "user.deactivated", actor, "user", user.id, reason)


def register_candidate(db: Session, settings: Settings, email, full_name, password, ip_address=None) -> User:
    """Candidates create their own account from the careers page (FR-PLT-01)."""
    user = _new_user(db, settings, email, full_name, password, [Role.CANDIDATE])
    audit.record(db, "user.registered", user, "user", user.id, ip_address=ip_address)
    bus.publish("user.created", db=db, user=user)
    db.commit()
    return user


def update_user(db: Session, actor: User, user_id: int, full_name=None, roles=None) -> User:
    user = get(db, user_id)
    changes = []
    if full_name is not None and full_name.strip() != user.full_name:
        user.full_name = full_name.strip()
        changes.append("name")
    if roles is not None:
        new_roles = sorted({str(r) for r in roles})
        if user.id == actor.id and Role.ADMIN not in new_roles:
            raise PermissionDenied("You cannot remove your own administrator role")
        if new_roles != user.role_names:
            old = ", ".join(user.role_names)
            user.set_roles(new_roles)
            changes.append(f"roles {old} -> {', '.join(new_roles)}")
    if changes:
        audit.record(db, "user.updated", actor, "user", user.id, "; ".join(changes))
        db.commit()
    return user


def set_active(db: Session, actor: User, user_id: int, active: bool) -> User:
    user = get(db, user_id)
    if user.id == actor.id and not active:
        raise PermissionDenied("You cannot deactivate your own account")
    if user.is_active != active:
        user.is_active = active
        audit.record(db, "user.reactivated" if active else "user.deactivated", actor, "user", user.id)
        db.commit()
    return user


def reset_password(db: Session, settings: Settings, actor: User, user_id: int, new_password: str) -> None:
    user = get(db, user_id)
    user.password_hash = hash_password(new_password, settings.security.bcrypt_rounds)
    audit.record(db, "user.password_reset", actor, "user", user.id)
    bus.publish("user.password_reset", db=db, user=user)
    db.commit()


def change_password(db: Session, settings: Settings, user: User, current_password: str, new_password: str) -> None:
    if not verify_password(current_password, user.password_hash):
        raise ValidationFailed("Current password is incorrect")
    if current_password == new_password:
        raise ValidationFailed("The new password must be different from the current one")
    user.password_hash = hash_password(new_password, settings.security.bcrypt_rounds)
    audit.record(db, "user.password_changed", user, "user", user.id)
    db.commit()


def ensure_bootstrap_admin(db: Session, settings: Settings) -> None:
    """Create the first administrator when the database has no users yet."""
    if repository.count(db) > 0:
        return
    security = settings.security
    user = _new_user(
        db, settings, security.bootstrap_admin_email, "System Administrator",
        security.bootstrap_admin_password, [Role.ADMIN],
    )
    audit.record(db, "user.created", None, "user", user.id, "bootstrap administrator", actor_email="system")
    db.commit()
    log.warning("Created bootstrap administrator %s. Change its password after the first login.", user.email)
