"""Authentication API (FR-PLT-01, FR-PLT-02, FR-PLT-03).

The session token is stored in an httpOnly cookie, which JavaScript cannot read
(NFR-SEC-04). SameSite=Strict prevents the cookie from being sent by other sites.
"""

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.config import Settings, get_app_settings
from app.database import get_db
from app.errors import NotAuthenticated
from app.platform.auth import service
from app.platform.auth.dependencies import SESSION_COOKIE, get_current_user
from app.platform.auth.schemas import ChangePasswordRequest, LoginRequest, RegisterRequest
from app.platform.users import service as users
from app.platform.users.models import User
from app.platform.users.schemas import UserOut

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _start_session(response: Response, settings: Settings, user: User) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        service.issue_token(settings, user),
        max_age=settings.app.token_expire_minutes * 60,
        httponly=True,
        secure=settings.security.cookie_secure,
        samesite="strict",
        path="/",
    )


@router.post("/login", response_model=UserOut)
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
):
    user = service.authenticate(db, body.email, body.password, _client_ip(request))
    _start_session(response, settings, user)
    return user


@router.post("/register", response_model=UserOut, status_code=201)
def register_candidate(
    body: RegisterRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
):
    user = users.register_candidate(db, settings, body.email, body.full_name, body.password, _client_ip(request))
    _start_session(response, settings, user)
    return user


@router.post("/logout", status_code=204)
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
):
    try:
        user = get_current_user(request, db, settings)
    except NotAuthenticated:
        user = None
    service.logout(db, user, _client_ip(request))
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    """The current user and roles; the front end builds its menu from the roles (FR-PLT-02)."""
    return user


@router.post("/change-password", status_code=204)
def change_password(
    body: ChangePasswordRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    user: User = Depends(get_current_user),
):
    users.change_password(db, settings, user, body.current_password, body.new_password)
