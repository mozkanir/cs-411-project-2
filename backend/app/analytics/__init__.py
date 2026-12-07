"""Module 3 – People Analytics & Workforce Intelligence.

Implemented: 3.2.1 HR Analytics Dashboard (``dashboard``, ``business``), 3.2.2 Workforce Planning &
Forecasting (``planning``), 3.2.3 Employee Retention & Attrition Prediction (``attrition``), 3.2.4 Skills &
Talent Intelligence (``skills``) and 3.2.5 Scenario Analysis & Decision Support (``scenarios``).

TODO 3.2.3 → 3.2.2: let the forecast use the attrition model's expected exits per department instead of the
     historical rate (``planning.forecast.project``), e.g. as a ``basis="model"`` option of the forecast.
TODO 3.2.3: retrain the attrition model on a schedule (e.g. monthly, after the payroll run is approved:
     subscribe to ``payroll.approved``) instead of only by hand.
TODO 3.2.4: keep a monthly snapshot of coverage per competency so skill gaps get a trend (levels have no
     history today); let the employee see "roles that fit you" on the career page (``skills.service.person``
     without rating, potential and risk); turn a skill target's remaining gap into requisitions (3.2.2 hiring plan).
TODO 3.2.5: let revenue grow with extra capacity where demand is not met (today revenue follows the objectives);
     a scenario scope for one department (the KPIs are company-wide, the department table shows each one);
     turn an accepted scenario's hires into draft requisitions (talent.recruitment); give the size of a raise an
     effect once the model learns it (a ``raise_pct`` feature in ``attrition.features``).
TODO Module 4 (4.2.3 AI-Powered HR Decision Support): reuse ``scenarios.simulation`` to rank recommended actions
     (hire, retain, train) by their net impact, with the same human decision (AD-25).
TODO Report section for Module 3 (docs/report_module3.md) with dashboard, workforce planning, attrition risk,
     skills intelligence and scenario analysis screenshots (AD-20…AD-25, the pipeline diagram, the heatmap, the
     model's validation figures, the scenario verdict, each change and the sensitivity chart).
"""
