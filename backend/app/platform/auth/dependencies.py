"""Authentication and authorization as reusable dependencies (Aspects style, AD-6).

Every protected endpoint declares ``Depends(get_current_user)`` or
``Depends(require_role(...))``. The checks live here once instead of being
repeated in business logic (NFR-SEC-02).
"""

import jwt
from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.config import Settings, get_app_settings
from app.database import get_db
from app.errors import NotAuthenticated, PermissionDenied
from app.platform.security import decode_access_token
from app.platform.users import repository as users
from app.platform.users.models import User

SESSION_COOKIE = "hrm_session"


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> User:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise NotAuthenticated("Not authenticated")
    try:
        user_id = decode_access_token(token, settings.security.secret_key)
    except jwt.InvalidTokenError:
        raise NotAuthenticated("Your session has expired. Please sign in again.") from None

    user = users.get(db, user_id)
    if user is None or not user.is_active:
        raise NotAuthenticated("Not authenticated")
    return user


def require_role(*roles: str):
    """Allow the request only if the user has at least one of the given roles."""

    def dependency(user: User = Depends(get_current_user)) -> User:
        if not user.has_any_role(*roles):
            raise PermissionDenied("You do not have permission to perform this action")
        return user

    return dependency
