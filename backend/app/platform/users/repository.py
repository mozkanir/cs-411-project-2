from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database import fold
from app.pagination import PageParams
from app.platform.users.models import User, UserRole


def get(db: Session, user_id: int) -> User | None:
    return db.get(User, user_id)


def get_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email))


def count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(User))


def add(db: Session, user: User) -> User:
    db.add(user)
    db.flush()
    return user


def search(
    db: Session, params: PageParams, query: str | None = None, role: str | None = None
) -> tuple[list[User], int]:
    stmt = select(User)
    if query:
        like = f"%{fold(query)}%"
        stmt = stmt.where(or_(func.fold(User.full_name).like(like), User.email.like(like)))
    if role:
        stmt = stmt.where(User.roles.any(UserRole.role == role))

    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = db.scalars(stmt.order_by(func.fold(User.full_name), User.id).offset(params.offset).limit(params.size)).all()
    return list(items), total


def active_ids_with_role(db: Session, role: str) -> list[int]:
    return list(db.scalars(select(User.id).where(User.is_active, User.roles.any(UserRole.role == role))).all())
