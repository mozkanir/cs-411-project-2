"""User administration API (FR-PLT-03, FR-PLT-04). Administrators only."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.config import Settings, get_app_settings
from app.database import get_db
from app.pagination import Page, PageParams, page_params
from app.platform.auth.dependencies import require_role
from app.platform.roles import Role
from app.platform.users import service
from app.platform.users.schemas import PasswordReset, UserCreate, UserOut, UserUpdate

router = APIRouter(prefix="/api/users", tags=["users"])
admin_only = require_role(Role.ADMIN)


@router.get("", response_model=Page[UserOut])
def list_users(
    q: str | None = Query(None, description="Search in name and email"),
    role: Role | None = None,
    params: PageParams = Depends(page_params),
    db: Session = Depends(get_db),
    _admin=Depends(admin_only),
):
    items, total = service.search(db, params, q, role)
    return Page(items=items, total=total, page=params.page, size=params.size)


@router.post("", response_model=UserOut, status_code=201)
def create_user(
    body: UserCreate,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    admin=Depends(admin_only),
):
    return service.create_user(db, settings, admin, body.email, body.full_name, body.password, body.roles)


@router.get("/{user_id}", response_model=UserOut)
def get_user(user_id: int, db: Session = Depends(get_db), _admin=Depends(admin_only)):
    return service.get(db, user_id)


@router.patch("/{user_id}", response_model=UserOut)
def update_user(user_id: int, body: UserUpdate, db: Session = Depends(get_db), admin=Depends(admin_only)):
    return service.update_user(db, admin, user_id, body.full_name, body.roles)


@router.post("/{user_id}/deactivate", response_model=UserOut)
def deactivate_user(user_id: int, db: Session = Depends(get_db), admin=Depends(admin_only)):
    return service.set_active(db, admin, user_id, False)


@router.post("/{user_id}/reactivate", response_model=UserOut)
def reactivate_user(user_id: int, db: Session = Depends(get_db), admin=Depends(admin_only)):
    return service.set_active(db, admin, user_id, True)


@router.post("/{user_id}/reset-password", status_code=204)
def reset_password(
    user_id: int,
    body: PasswordReset,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    admin=Depends(admin_only),
):
    service.reset_password(db, settings, admin, user_id, body.new_password)
