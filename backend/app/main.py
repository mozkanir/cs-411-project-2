"""Application entry point.

Builds the FastAPI application: the REST API under ``/api`` and the static
front end, which is only a client of that API (AD-8).

Run with:  uv run uvicorn app.main:app --reload
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from sqlalchemy.engine import Engine

from app.config import Settings, get_settings
from app.core_hr.attendance import router as attendance_router
from app.core_hr.employees import router as employees_router
from app.core_hr.leave import router as leave_router
from app.core_hr.leave import service as leave_service
from app.core_hr.organization import router as organization_router
from app.core_hr.payroll import router as payroll_router
from app.core_hr.requests import router as requests_router
from app.core_hr.team import router as team_router
from app.database import Database, create_db_engine
from app.errors import register_error_handlers
from app.platform import health
from app.platform.audit import router as audit_router
from app.platform.auth import router as auth_router
from app.platform.events import bus
from app.platform.notifications import handlers as notification_handlers
from app.platform.notifications import router as notifications_router
from app.platform.privacy import configure_encryption, derive_key
from app.platform.users import handlers as user_handlers
from app.platform.users import router as users_router
from app.platform.users import service as users_service

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


class FrontendFiles(StaticFiles):
    """Static front end. Browsers must revalidate each file (a cheap 304 when unchanged),
    so a new version of a page, script or style sheet is used right away."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


def register_event_subscriptions() -> None:
    """All event subscriptions are registered here, in one place (AD-4)."""
    bus.clear()
    notification_handlers.register(bus)
    user_handlers.register(bus)


def create_app(settings: Settings | None = None, engine: Engine | None = None) -> FastAPI:
    settings = settings or get_settings()
    database = Database(engine or create_db_engine(settings.app.database_url))
    configure_encryption(settings.security.encryption_key or derive_key(settings.security.secret_key))

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        database.create_tables()
        register_event_subscriptions()
        with database.session_factory() as db:
            users_service.ensure_bootstrap_admin(db, settings)
            leave_service.ensure_default_leave_types(db, settings)
        yield

    app = FastAPI(title=settings.app.name, version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.database = database

    register_error_handlers(app)

    # REST API routers
    app.include_router(health.router)
    app.include_router(auth_router.router)
    app.include_router(users_router.router)
    app.include_router(audit_router.router)
    app.include_router(notifications_router.router)
    app.include_router(organization_router.router)
    app.include_router(employees_router.router)
    app.include_router(attendance_router.router)
    app.include_router(leave_router.router)
    app.include_router(payroll_router.router)
    app.include_router(requests_router.router)
    app.include_router(team_router.router)

    # Static front end, mounted last so that /api routes take precedence.
    if settings.frontend_path.is_dir():
        app.mount("/", FrontendFiles(directory=settings.frontend_path, html=True), name="frontend")

    return app


app = create_app()
