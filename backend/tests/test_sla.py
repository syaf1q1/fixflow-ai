from datetime import datetime, timedelta, timezone

from app.sla import is_overdue, queue_sort_key, sla_due

T0 = datetime(2026, 12, 15, 9, 0, tzinfo=timezone.utc)


def test_due_times_by_urgency():
    assert sla_due(T0, "emergency") == T0 + timedelta(hours=1)
    assert sla_due(T0, "high") == T0 + timedelta(hours=24)
    assert sla_due(T0, "normal") == T0 + timedelta(days=3)
    assert sla_due(T0, "low") == T0 + timedelta(days=7)


def test_unsorted_ticket_uses_normal_due_time():
    assert sla_due(T0, None) == T0 + timedelta(days=3)
    assert sla_due(T0, "nonsense") == T0 + timedelta(days=3)


def test_overdue_only_when_open():
    late = T0 + timedelta(hours=2)
    assert is_overdue(T0, "emergency", "open", late)
    assert not is_overdue(T0, "emergency", "closed", late)
    assert not is_overdue(T0, "low", "auto_replied", T0 + timedelta(days=30))
    assert not is_overdue(T0, "normal", "open", late)


def test_queue_order_emergency_then_overdue_then_due_time():
    now = T0 + timedelta(days=4)
    tickets = {
        "low_new": (now - timedelta(hours=1), "low", "open"),
        "normal_overdue": (T0, "normal", "assigned"),
        "emergency_new": (now - timedelta(minutes=5), "emergency", "open"),
        "high_new": (now - timedelta(hours=1), "high", "open"),
    }
    order = sorted(tickets, key=lambda k: queue_sort_key(*tickets[k], now))
    assert order == ["emergency_new", "normal_overdue", "high_new", "low_new"]
