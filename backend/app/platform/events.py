"""In-process event bus (Publish-Subscribe style, AD-4).

A module publishes an event such as ``employee.hired`` without knowing who
listens to it. Other modules subscribe handlers to the events they care about.
All subscriptions are registered in one place at startup (see ``app/main.py``).

A failing handler is logged and does not affect the publisher or the other
handlers (Reliability).
"""

import logging
from collections import defaultdict
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)

Handler = Callable[..., Any]


class EventBus:
    def __init__(self) -> None:
        self._subscribers: dict[str, list[Handler]] = defaultdict(list)

    def subscribe(self, event_name: str, handler: Handler) -> None:
        self._subscribers[event_name].append(handler)

    def publish(self, event_name: str, **payload: Any) -> None:
        for handler in list(self._subscribers[event_name]):
            try:
                handler(**payload)
            except Exception:
                log.exception("Handler %s failed for event %s", handler.__name__, event_name)

    def subscribers(self, event_name: str) -> list[Handler]:
        return list(self._subscribers[event_name])

    def clear(self) -> None:
        self._subscribers.clear()


bus = EventBus()
