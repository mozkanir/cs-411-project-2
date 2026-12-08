"""Registry of all database models.

Importing this module imports every module's ``models.py`` so that their tables
are registered on ``Base.metadata`` before the tables are created. When a new
module with models is added, import its models here.
"""

from app.core_hr.attendance import models as attendance_models  # noqa: F401
from app.core_hr.employees import models as employee_models  # noqa: F401
from app.core_hr.leave import models as leave_models  # noqa: F401
from app.core_hr.payroll import models as payroll_models  # noqa: F401
from app.core_hr.requests import models as request_models  # noqa: F401
from app.core_hr.organization import models as organization_models  # noqa: F401
from app.platform.audit import models as audit_models  # noqa: F401
from app.platform.notifications import models as notification_models  # noqa: F401
from app.platform.users import models as user_models  # noqa: F401
from app.talent.competencies import models as competency_models  # noqa: F401
from app.talent.recruitment import models as recruitment_models  # noqa: F401
from app.talent.onboarding import models as onboarding_models  # noqa: F401
from app.talent.performance import models as performance_models  # noqa: F401
from app.talent.learning import models as learning_models  # noqa: F401
from app.talent.career import models as career_models  # noqa: F401
from app.analytics.business import models as business_models  # noqa: F401
from app.analytics.planning import models as planning_models  # noqa: F401
from app.analytics.attrition import models as attrition_models  # noqa: F401
from app.analytics.skills import models as skills_models  # noqa: F401
from app.analytics.scenarios import models as scenario_models  # noqa: F401
from app.ai.copilot import models as copilot_models  # noqa: F401
from app.ai.workflows import models as workflow_models  # noqa: F401
from app.ai.decisions import models as decision_models  # noqa: F401
from app.ai.engagement import models as engagement_models  # noqa: F401
