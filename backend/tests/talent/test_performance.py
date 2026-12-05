"""Performance of the applicant list (NFR-PERF-03): 10,000 applications to one posting.

Skip with:  uv run pytest -m "not perf"
"""

import json
import random
import time

import pytest
from sqlalchemy import insert

from app.database import utcnow
from app.platform.users.models import User
from app.talent.recruitment.models import Application

pytestmark = pytest.mark.perf

APPLICATIONS = 10_000


@pytest.fixture
def crowded_posting(client, company, open_posting, db):
    posting_id = open_posting()
    rng = random.Random(7)
    now = utcnow()
    db.execute(insert(User), [{"email": f"applicant{i}@mail.com", "full_name": f"Applicant {i}",
                               "password_hash": "x", "is_active": True, "created_at": now, "updated_at": now}
                              for i in range(APPLICATIONS)])
    first_id = db.query(User.id).filter(User.email == "applicant0@mail.com").scalar()
    stages = ["applied", "screening", "interview", "offer", "rejected"]
    db.execute(insert(Application), [{
        "posting_id": posting_id, "applicant_user_id": first_id + i, "full_name": f"Applicant {i}",
        "email": f"applicant{i}@mail.com", "skills": json.dumps([]), "match_score": round(rng.uniform(0, 100), 1),
        "stage": rng.choice(stages), "stage_changed_at": now, "created_at": now, "updated_at": now}
        for i in range(APPLICATIONS)])
    db.commit()
    return posting_id


def timed(client, params):
    start = time.perf_counter()
    response = client.get("/api/applications", params=params)
    elapsed = time.perf_counter() - start
    assert response.status_code == 200, response.text
    return response.json(), elapsed


def test_nfr_perf_03_applicant_list_with_10000_applications(client, company, crowded_posting, as_person):
    as_person(company.recruiter)
    for params in ({"posting_id": crowded_posting},                                   # sorted by score
                   {"posting_id": crowded_posting, "stage": "active", "min_score": 60},
                   {"posting_id": crowded_posting, "q": "applicant 99", "sort": "name"},
                   {"posting_id": crowded_posting, "page": 400, "sort": "newest"}):
        page, elapsed = timed(client, params)
        assert elapsed < 1.0, f"{params} took {elapsed:.2f} s"
    page, _ = timed(client, {"posting_id": crowded_posting})
    scores = [a["match_score"] for a in page["items"]]
    assert page["total"] == APPLICATIONS and scores == sorted(scores, reverse=True)
