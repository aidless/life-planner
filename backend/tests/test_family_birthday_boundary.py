"""Boundary regression: leap-day birthdays in non-leap years.

Found by the 2026-12-04 five-questions audit. `get_upcoming_birthdays`
called `bday.replace(year=today.year)`, which raises
`ValueError: day is out of range for month` for a 02-29 birthday whenever
the current year is not a leap year (2026, 2027, ...). The exception
escaped the `/api/family/upcoming` route as a 500, and inside
`dashboard.build_dashboard` it was swallowed by `except Exception`,
silently turning the whole family dimension into score=0.

Rule adopted: in a non-leap year the birthday is observed on 02-28.
"""

from datetime import date


def test_next_birthday_leap_day_in_non_leap_year():
    from app.modules.family.services import _next_birthday

    assert _next_birthday(date(2000, 2, 29), date(2026, 1, 1)) == date(2026, 2, 28)
    # After the observed date the next occurrence rolls to next year.
    assert _next_birthday(date(2000, 2, 29), date(2026, 3, 1)) == date(2027, 2, 28)


def test_next_birthday_leap_day_in_leap_year():
    from app.modules.family.services import _next_birthday

    assert _next_birthday(date(2000, 2, 29), date(2028, 1, 1)) == date(2028, 2, 29)


def test_next_birthday_ordinary_date_and_today():
    from app.modules.family.services import _next_birthday

    assert _next_birthday(date(1990, 12, 31), date(2026, 12, 31)) == date(2026, 12, 31)
    assert _next_birthday(date(1990, 12, 31), date(2026, 1, 1)) == date(2026, 12, 31)
    assert _next_birthday(date(1990, 1, 1), date(2026, 1, 2)) == date(2027, 1, 1)


def test_upcoming_birthdays_leap_day_does_not_raise(monkeypatch):
    """End-to-end through the service with a Feb-29 member and a fake clock."""
    from app.modules.family import services

    class _Member:
        id = 1
        name = "Leap"
        relation = "friend"
        birthday = date(2000, 2, 29).isoformat()

    class _FrozenDatetime:
        @classmethod
        def now(cls):
            return __import__("datetime").datetime(2026, 2, 20, 12, 0, 0)

        strptime = staticmethod(__import__("datetime").datetime.strptime)

    monkeypatch.setattr(services, "list_members", lambda db, user_id: [_Member()])
    monkeypatch.setattr(services, "datetime", _FrozenDatetime)

    out = services.get_upcoming_birthdays(db=None, user_id=1)
    assert out == [
        {
            "member_id": 1,
            "name": "Leap",
            "relation": "friend",
            "birthday": date(2000, 2, 29).isoformat(),
            "days_until": 8,
        }
    ]
