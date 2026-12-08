"""Events that start a workflow (Publish-Subscribe, AD-4, FR-AI-09).

A handler runs inside the publisher's transaction and only adds the workflow. Its steps are performed later by the
engine, so a workflow can neither slow down nor break the action that published the event. If the publisher's
transaction is undone, the workflow never existed.
"""

from datetime import date

from app.ai.workflows import engine, service
from app.ai.workflows.definitions import EventTrigger, WorkflowCatalog, WorkflowDefinition
from app.platform.events import EventBus
from app.platform.users import service as users


def _starter(definition: WorkflowDefinition, trigger: EventTrigger):
    def start_workflow(db, actor=None, started: list | None = None, **payload):
        if any(str(payload.get(name)) != value for name, value in trigger.match.items()):
            return
        user_id = payload.get(trigger.requester)
        if user_id is None:  # e.g. a person without a manager
            return
        requester = users.get(db, user_id)
        data = {}
        for field, name in trigger.fields.items():
            value = payload.get(name)
            data[field] = value.isoformat() if isinstance(value, date) else value
        values, labels = service.read_form(db, definition, data, requester)
        instance = engine.create(db, definition, requester, values, labels, started_by=trigger.event, actor=actor)
        if started is not None:
            started.append(instance)
    return start_workflow


def register(bus: EventBus, catalog: WorkflowCatalog) -> None:
    for definition in catalog.definitions:
        for trigger in definition.events:
            bus.subscribe(trigger.event, _starter(definition, trigger))
