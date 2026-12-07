"""Module 3 – People Analytics & Workforce Intelligence.

Implemented: 3.2.1 HR Analytics Dashboard (``dashboard``, ``business``), 3.2.2 Workforce Planning &
Forecasting (``planning``), 3.2.3 Employee Retention & Attrition Prediction (``attrition``) and 3.2.4 Skills &
Talent Intelligence (``skills``).

TODO 3.2.3 → 3.2.2: let the forecast use the attrition model's expected exits per department instead of the
     historical rate (``planning.forecast.project``), e.g. as a ``basis="model"`` option of the forecast.
TODO 3.2.3: retrain the attrition model on a schedule (e.g. monthly, after the payroll run is approved:
     subscribe to ``payroll.approved``) instead of only by hand.
TODO 3.2.4: keep a monthly snapshot of coverage per competency so skill gaps get a trend (levels have no
     history today); let the employee see "roles that fit you" on the career page (``skills.service.person``
     without rating, potential and risk); turn a skill target's remaining gap into requisitions (3.2.2 hiring plan).
TODO 3.2.5 Scenario analysis: simulate hires, exits, raises and trainings on top of the dashboard formulas
     (``kpis``), the forecast models and the skill coverage (``skills.matching``); a scenario can start as a copy
     of a workforce plan (``planning``).
TODO Report section for Module 3 (docs/report_module3.md) with dashboard, workforce planning, attrition risk and
     skills intelligence screenshots (AD-20…AD-23, the pipeline diagram, the heatmap and the model's validation
     figures).
"""
