"""Tests of the in-process event bus (AD-4)."""

from app.platform.events import EventBus


def test_subscribers_receive_published_event_payload():
    bus = EventBus()
    received = []
    bus.subscribe("employee.hired", lambda **data: received.append(data))

    bus.publish("employee.hired", employee_id=7)

    assert received == [{"employee_id": 7}]


def test_publishing_event_without_subscribers_does_nothing():
    EventBus().publish("leave.approved", leave_id=1)


def test_failing_subscriber_does_not_affect_other_subscribers():
    bus = EventBus()
    received = []

    def broken_handler(**_data):
        raise RuntimeError("boom")

    bus.subscribe("employee.hired", broken_handler)
    bus.subscribe("employee.hired", lambda **data: received.append(data))

    bus.publish("employee.hired", employee_id=7)  # must not raise

    assert received == [{"employee_id": 7}]
