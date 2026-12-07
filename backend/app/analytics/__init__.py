"""Module 3 – People Analytics & Workforce Intelligence.

Implemented: 3.2.1 HR Analytics Dashboard (``dashboard``, ``business``), 3.2.2 Workforce Planning &
Forecasting (``planning``) and 3.2.3 Employee Retention & Attrition Prediction (``attrition``).

TODO 3.2.3 → 3.2.2: let the forecast use the attrition model's expected exits per department instead of the
     historical rate (``planning.forecast.project``), e.g. as a ``basis="model"`` option of the forecast.
TODO 3.2.3: retrain the attrition model on a schedule (e.g. monthly, after the payroll run is approved:
     subscribe to ``payroll.approved``) instead of only by hand.
TODO 3.2.4 Skills & talent intelligence: organization-wide skill gaps from ``competencies.all_employee_levels``.
TODO 3.2.5 Scenario analysis: simulate hires, exits and raises on top of the dashboard formulas (``kpis``)
     and the forecast models; a scenario can start as a copy of a workforce plan (``planning``).
TODO Report section for Module 3 (docs/report_module3.md) with dashboard, workforce planning and attrition
     risk screenshots (AD-20/AD-21, the pipeline diagram and the model's validation figures).
"""
