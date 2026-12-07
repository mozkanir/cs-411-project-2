"""HR analytics dashboard API (FR-ANL-01…08).

HR and executives see the whole company or a department; managers see their own
organization. The service decides what each of them may see (NFR-PRV-08).
"""

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.analytics.dashboard import service
from app.analytics.dashboard.schemas import Dashboard
from app.config import Settings, get_app_settings
from app.database import get_db
from app.platform.auth.dependencies import require_role
from app.platform.roles import Role

router = APIRouter(prefix="/api/analytics", tags=["analytics"])

readers = require_role(Role.HR, Role.EXECUTIVE, Role.MANAGER)


@router.get("/dashboard", response_model=Dashboard)
def dashboard(department_id: int | None = None, months: int | None = Query(None, ge=3, le=24),
              db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
              user=Depends(readers)):
    return service.dashboard(db, settings, user, department_id, months)


@router.get("/dashboard.csv")
def dashboard_csv(department_id: int | None = None, months: int | None = Query(None, ge=3, le=24),
                  db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
                  user=Depends(readers)):
    filename, content = service.dashboard_csv(db, settings, user, department_id, months)
    return Response(content, media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})
