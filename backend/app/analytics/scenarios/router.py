"""Scenario analysis & decision support API (FR-ANL-27…32).

HR and executives prepare scenarios, simulate them and compare them; only executives accept or reject a
submitted scenario, because the decision about the company's workforce is theirs (stakeholder 7).
"""

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.analytics.scenarios import service
from app.analytics.scenarios.schemas import Comparison, DecisionIn, ScenarioIn, ScenarioOut, SimulationResult
from app.config import Settings, get_app_settings
from app.database import get_db
from app.platform.auth.dependencies import require_role
from app.platform.roles import Role

router = APIRouter(prefix="/api/analytics/scenarios", tags=["analytics"])

planners = require_role(Role.HR, Role.EXECUTIVE)
executives = require_role(Role.EXECUTIVE)


@router.get("", response_model=list[ScenarioOut])
def list_scenarios(db: Session = Depends(get_db), user=Depends(planners)):
    return service.list_scenarios(db, user)


@router.post("", response_model=ScenarioOut, status_code=201)
def create_scenario(body: ScenarioIn, db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
                    user=Depends(planners)):
    return service.create_scenario(db, settings, user, body)


@router.post("/simulate", response_model=SimulationResult)
def simulate(body: ScenarioIn, db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
             user=Depends(planners)):
    """Simulate a scenario without saving it (what-if while editing)."""
    return service.simulate(db, settings, user, body)


@router.get("/compare", response_model=Comparison)
def compare(ids: list[int] = Query(..., description="Scenario ids, e.g. ?ids=1&ids=2"), db: Session = Depends(get_db),
            settings: Settings = Depends(get_app_settings), user=Depends(planners)):
    return service.compare(db, settings, user, ids)


@router.get("/{scenario_id}", response_model=ScenarioOut)
def get_scenario(scenario_id: int, db: Session = Depends(get_db), user=Depends(planners)):
    return service.get_scenario(db, user, scenario_id)


@router.put("/{scenario_id}", response_model=ScenarioOut)
def update_scenario(scenario_id: int, body: ScenarioIn, db: Session = Depends(get_db),
                    settings: Settings = Depends(get_app_settings), user=Depends(planners)):
    return service.update_scenario(db, settings, user, scenario_id, body)


@router.delete("/{scenario_id}", status_code=204)
def delete_scenario(scenario_id: int, db: Session = Depends(get_db), user=Depends(planners)):
    service.delete_scenario(db, user, scenario_id)


@router.get("/{scenario_id}/result", response_model=SimulationResult)
def result(scenario_id: int, db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
           user=Depends(planners)):
    return service.simulate_saved(db, settings, user, scenario_id)


@router.get("/{scenario_id}/result.csv")
def result_csv(scenario_id: int, db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
               user=Depends(planners)):
    filename, content = service.result_csv(db, settings, user, scenario_id)
    return Response(content, media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.post("/{scenario_id}/copy", response_model=ScenarioOut, status_code=201)
def copy_scenario(scenario_id: int, db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
                  user=Depends(planners)):
    return service.copy_scenario(db, settings, user, scenario_id)


@router.post("/{scenario_id}/submit", response_model=ScenarioOut)
def submit(scenario_id: int, db: Session = Depends(get_db), user=Depends(planners)):
    return service.submit(db, user, scenario_id)


@router.post("/{scenario_id}/decide", response_model=ScenarioOut)
def decide(scenario_id: int, body: DecisionIn, db: Session = Depends(get_db), user=Depends(executives)):
    return service.decide(db, user, scenario_id, body)


@router.post("/{scenario_id}/plan", response_model=ScenarioOut)
def to_plan(scenario_id: int, db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
            user=Depends(planners)):
    """Turn an accepted scenario into a draft workforce plan."""
    return service.to_plan(db, settings, user, scenario_id)
