# Module 2 (talent) – Interface for Other Modules

This note lists what the `talent` module offers to Module 3 (analytics) and Module 4 (ai).
Following AD-3, other modules use **only** these service functions and events, never
`talent` repositories or models. Function names may still change slightly during
implementation; this file will be kept up to date.

All service functions take the database session `db` as their first argument and return
plain Pydantic schemas (no database objects).

## Service functions

### `app.talent.competencies.service` (AD-12)

| Function | Returns |
|---|---|
| `list_competencies(db)` | all competencies: `id`, `name`, `category` |
| `required_levels(db, position_id)` | `{competency_id: required_level}` for a position |
| `employee_levels(db, employee_id)` | `{competency_id: level}` assessed for an employee |
| `all_employee_levels(db)` | `{employee_id: {competency_id: level}}` – bulk, for analytics |
| `all_required_levels(db)` | `{position_id: {competency_id: required_level}}` – bulk, for skills intelligence (3.2.4) |
| `assessed_on(db)` | `{employee_id: day of the latest assessment}` – bulk, for skills intelligence |
| `skill_gaps(db, employee_id, position_id)` | list of `competency_id`, `required`, `current`, `gap` |
| `readiness(required, current)` | percent of the required levels an employee has |

### `app.talent.recruitment.service`

| Function | Returns |
|---|---|
| `recruitment_stats(db, start, end)` | per requisition: applications, hires, days to hire, applications per stage |
| `application_facts(db, settings, start, end)` | per application received in the period (or hired in it): position, requisition, internal flag, applied and hired dates, furthest stage reached, match score – no personal data (used by the HR dashboard) |
| `requisition_facts(db)` | every requisition: position, status, seats, filled seats, created and decided dates (used by the HR dashboard) |
| `register_screener(screener)` | replaces the default rule-based match score (AD-13). `screener` has `score(applicant_skills, required_levels) -> float` between 0 and 100 |

### `app.talent.performance.service`

| Function | Returns |
|---|---|
| `latest_ratings(db)` | `{employee_id: final_rating}` from the last completed review (1–5) |
| `weighted_progress(goals)` / `progress(goal)` | helpers behind `goal_progress` |
| `goal_progress(db, cycle_id)` | per employee: weighted goal progress in percent |
| `current_goal_progress(db)` | the name of the open review cycle that started last and `goal_progress` for it (used by the HR dashboard) |

### `app.talent.learning.service`

| Function | Returns |
|---|---|
| `training_history(db, employee_id=None)` | completed enrollments: employee, program, completion date |
| `recommend_trainings(db, employee_id, position_id=None)` | programs that close the employee's skill gaps, best first |
| `program_facts(db)` | open programs: levels they develop, capacity, seats taken, requested and approved participants – bulk, for skills intelligence (3.2.4) |

### `app.talent.career.service`

| Function | Returns |
|---|---|
| `potential_ratings(db)` | `{employee_id: "low" \| "medium" \| "high"}` |
| `nine_box(db)` | per employee: performance, potential, box (1–9), high-potential flag |
| `succession_coverage(db)` | per critical position: successors and whether one is ready now |

## Events published by `talent`

Payloads always include `db` and `actor`, like the Core HR events. Subscribe in
`register_event_subscriptions()` in `app/main.py`.

| Event | Extra payload |
|---|---|
| `requisition.submitted` | `requisition_id`, `position_title` |
| `requisition.decided` | `requisition_id`, `approved`, `manager_user_id` |
| `application.submitted` | `application_id`, `posting_title` |
| `application.stage_changed` | `application_id`, `from_stage`, `to_stage`, `applicant_user_id` |
| `interview.scheduled` | `interview_id`, `scheduled_at`, `interviewer_user_ids`, `applicant_user_id` |
| `candidate.hired` | `application_id`, `employee_id`, `internal` (bool) |
| `checklist.created` | `checklist_id`, `kind`, `employee_name`, `start_date` |
| `checklist.task_assigned` | `task_id`, `title`, `assignee_user_id`, `due_date`, `employee_name`, `kind` |
| `feedback.requested` | `request_id`, `reviewer_user_id`, `reviewee_name` |
| `feedback.given` | `user_id`, `from_name`, `kind` |
| `review.completed` | `review_id`, `employee_id`, `user_id`, `rating`, `cycle_name` |
| `enrollment.requested` | `enrollment_id`, `program_title`, `employee_name`, `approver_user_ids`, `manager_user_id` |
| `enrollment.decided` | `enrollment_id`, `program_title`, `approved`, `user_id` |

## Events `talent` subscribes to

| Event | Reaction |
|---|---|
| `employee.hired` (core_hr) | creates the onboarding checklist (AD-10) |
| `employee.terminated` (core_hr) | creates the offboarding checklist (AD-10) |

## Suggested split of AI features

- **Module 2 (talent)** owns the data and a simple, explainable rule-based logic: the match score, skill gaps and training recommendations.
- **Module 4 (ai)** may add AI on top: register an AI screener with `register_screener`, or use `skill_gaps` and `recommend_trainings` in the HR Copilot.
- **Module 3 (analytics)** reads the bulk functions above for dashboards, skills intelligence and attrition features. The HR dashboard (3.2.1) uses `application_facts`, `requisition_facts`, `latest_ratings`, `current_goal_progress` and `succession_coverage`; skills intelligence (3.2.4) uses `all_required_levels`, `all_employee_levels`, `assessed_on`, `program_facts`, `potential_ratings`, `list_paths` and `succession_coverage`.
