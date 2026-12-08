"""Recognition programs (FR-AI-22): HR opens a campaign, people nominate colleagues, HR selects, everyone sees the wall.

Everyday thanks stay in continuous feedback (FR-TAL-12). A campaign adds what that does not have: categories, a period,
a selection and awards. HR sees how many recognition notes a nominee received, read from there.

Reasons are stored encrypted and read only by HR and by the person who wrote them. The wall shows the citation of HR.
"""

import json
from collections import defaultdict
from datetime import date

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai.engagement import repository as repo
from app.ai.engagement.models import Award, Campaign, Nomination
from app.ai.engagement.schemas import (
    Announcement,
    CampaignIn,
    CampaignOut,
    NominationIn,
    NominationOut,
    Nominee,
    WallEntry,
)
from app.ai.names import person_name
from app.core_hr.employees import service as employees
from app.database import utcnow
from app.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.platform.audit import service as audit
from app.platform.events import bus
from app.talent.performance import service as performance

WALL_SIZE = 60


def _status(campaign: Campaign) -> str:
    if campaign.announced_at:
        return "announced"
    today = date.today()
    return "planned" if today < campaign.starts_on else "open" if today <= campaign.ends_on else "selection"


def _get(db: Session, campaign_id: int) -> Campaign:
    campaign = repo.get_campaign(db, campaign_id)
    if campaign is None:
        raise NotFound("Campaign not found")
    return campaign


def _out(campaign: Campaign, mine: list[Nomination]) -> CampaignOut:
    return CampaignOut(id=campaign.id, title=campaign.title, description=campaign.description,
                       categories=json.loads(campaign.categories), starts_on=campaign.starts_on,
                       ends_on=campaign.ends_on, status=_status(campaign),
                       my_categories=[n.category for n in mine if n.campaign_id == campaign.id])


def open_campaigns(db: Session) -> int:
    return sum(1 for c in repo.campaigns(db) if _status(c) == "open")


def list_campaigns(db: Session, user) -> list[CampaignOut]:
    mine = repo.nominations(db, nominator_id=user.id)
    return [_out(c, mine) for c in repo.campaigns(db)]


def create(db: Session, user, data: CampaignIn) -> CampaignOut:
    if data.ends_on < date.today():
        raise ValidationFailed("The last day must not be in the past")
    campaign = repo.add(db, Campaign(title=data.title, description=data.description,
                                     categories=json.dumps(data.categories, ensure_ascii=False), starts_on=data.starts_on,
                                     ends_on=data.ends_on, created_by_name=person_name(db, user)))
    audit.record(db, "campaign.created", user, "campaign", campaign.id, campaign.title)
    db.commit()
    return _out(campaign, [])


def delete(db: Session, user, campaign_id: int) -> None:
    campaign = _get(db, campaign_id)
    if repo.nominations(db, campaign.id):
        raise Conflict("There are nominations already, so the campaign cannot be deleted")
    audit.record(db, "campaign.deleted", user, "campaign", campaign.id, campaign.title)
    repo.remove(db, campaign)
    db.commit()


# ---------- Nominations ----------

def _nomination_out(n: Nomination, names: dict) -> NominationOut:
    return NominationOut(id=n.id, category=n.category, employee_name=names[n.employee_id].full_name,
                         nominator_name=n.nominator_name, reason=n.reason, created_at=n.created_at)


def nominate(db: Session, user, campaign_id: int, data: NominationIn) -> NominationOut:
    campaign = _get(db, campaign_id)
    if _status(campaign) != "open":
        raise Conflict("Nominations are not open")
    if data.category not in json.loads(campaign.categories):
        raise ValidationFailed("Choose a category of this campaign")
    employee = employees.get(db, data.employee_id)
    if employee.user_id == user.id:
        raise ValidationFailed("You cannot nominate yourself")
    if not employee.is_active:
        raise ValidationFailed("You can only nominate current employees")
    try:
        nomination = repo.add(db, Nomination(
            campaign_id=campaign.id, category=data.category, employee_id=employee.id, nominator_id=user.id,
            nominator_name=person_name(db, user), reason=data.reason))
    except IntegrityError:
        db.rollback()
        raise Conflict("You have already nominated someone in this category") from None
    audit.record(db, "campaign.nominated", user, "campaign", campaign.id, data.category)
    db.commit()
    return _nomination_out(nomination, employees.directory(db, [employee.id]))


def my_nominations(db: Session, user) -> list[NominationOut]:
    mine = repo.nominations(db, nominator_id=user.id)
    names = employees.directory(db, {n.employee_id for n in mine})
    return [_nomination_out(n, names) for n in reversed(mine)]


def nominees(db: Session, user, campaign_id: int) -> list[Nominee]:
    """Everyone nominated, for the selection by HR. HR members do not see nominations of themselves."""
    campaign = _get(db, campaign_id)
    me = employees.viewer_record(db, user)
    grouped = defaultdict(list)
    for n in repo.nominations(db, campaign.id):
        if me is None or n.employee_id != me.id:
            grouped[n.category, n.employee_id].append(n)
    people = employees.directory(db, {employee_id for _category, employee_id in grouped})
    notes = {i: sum(1 for note in performance.list_notes(db, user, i) if note.kind == "recognition") for i in people}
    order = json.loads(campaign.categories)
    return [Nominee(category=category, employee_id=i, full_name=people[i].full_name, position_title=people[i].position_title,
                    department_name=people[i].department_name, recognition_notes=notes[i],
                    nominations=[_nomination_out(n, people) for n in items])
            for (category, i), items in sorted(grouped.items(), key=lambda x: (order.index(x[0][0]), -len(x[1]),
                                                                               people[x[0][1]].full_name))]


# ---------- Awards ----------

def announce(db: Session, user, campaign_id: int, data: Announcement) -> CampaignOut:
    """HR selects the winners; this ends the campaign. Winners and their managers are told, and the wall shows them."""
    campaign = _get(db, campaign_id)
    nominated = {(n.category, n.employee_id) for n in repo.nominations(db, campaign.id)}
    chosen = {(w.category, w.employee_id) for w in data.winners}
    if len(chosen) != len(data.winners):
        raise ValidationFailed("A person can win a category only once")
    if not chosen <= nominated:
        raise ValidationFailed("Only nominated people can win, in the category they were nominated for")
    me = employees.viewer_record(db, user)
    if me is not None and any(employee_id == me.id for _category, employee_id in chosen):
        raise PermissionDenied("You cannot select yourself; ask a colleague in HR")
    winners = {i: employees.get(db, i) for _category, i in chosen}
    if any(not e.is_active for e in winners.values()):
        raise ValidationFailed("Only current employees can win")
    if not repo.announce(db, campaign.id, utcnow()):
        raise Conflict("The winners have already been announced")
    repo.add_all(db, [Award(campaign_id=campaign.id, category=w.category, employee_id=w.employee_id, citation=w.citation)
                      for w in data.winners])
    audit.record(db, "campaign.announced", user, "campaign", campaign.id, f"{campaign.title}: {len(chosen)} award(s)")
    for category, employee_id in sorted(chosen):
        e = winners[employee_id]
        bus.publish("award.given", db=db, campaign_title=campaign.title, category=category, winner_name=e.full_name,
                    winner_user_id=e.user_id, manager_user_id=e.manager.user_id if e.manager else None)
    db.commit()
    db.refresh(campaign)
    return _out(campaign, repo.nominations(db, campaign.id, user.id))


def wall(db: Session) -> list[WallEntry]:
    found = repo.awards(db, WALL_SIZE)
    people = employees.directory(db, {a.employee_id for a, _campaign in found})
    return [WallEntry(campaign_title=c.title, category=a.category, full_name=people[a.employee_id].full_name,
                      position_title=people[a.employee_id].position_title,
                      department_name=people[a.employee_id].department_name, citation=a.citation,
                      announced_at=c.announced_at) for a, c in found]
